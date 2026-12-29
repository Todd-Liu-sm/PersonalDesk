"""只接收用户逐库开启的专用收件夹。监听不递归、不跟随链接、不传播删除。"""

import asyncio
import os
import sqlite3
import stat
import time
from contextlib import suppress
from pathlib import Path

from watchfiles import awatch

from . import intake
from .core import Problem, ensure, event, now
from .formats import MAX_FILE, MAX_TEXT

ACCEPT = {".txt", ".md", ".json", ".jsonl", ".zip"}
SOURCE = "本机收件夹"


def signature(st):
    # Windows 在原子改名后，路径与打开句柄的 ctime 含义可能不同。
    return f"{st.st_dev}-{st.st_ino}-{st.st_mtime_ns}-{st.st_size}"


def available(db):
    return bool(db.execute("SELECT enabled FROM inbox").fetchone()[0])


def trusted_path(path):
    return not path.is_symlink() and not path.is_junction() and path.resolve() == path.absolute()


class Inbox:
    def __init__(self, libraries, pulse):
        self.libraries = libraries
        self.pulse = pulse
        self.tasks = {}
        self.alerts = {}
        self.switch = asyncio.Lock()

    def folder(self, key):
        self.libraries.path(key)
        return self.libraries.root / "inbox" / key

    def setup(self, key):
        folder = self.folder(key)
        for path in [folder.parent, folder]:
            ensure(trusted_path(path), "收件夹不能使用链接或目录联接。")
            path.mkdir(mode=0o700, exist_ok=True)
        return folder

    def status(self, key):
        with self.libraries.open(key) as db:
            receipts = [
                dict(row)
                for row in db.execute(
                    "SELECT name,at,state,reason FROM receipts ORDER BY at DESC LIMIT 15"
                )
            ]
            enabled = available(db)
        return {
            "enabled": enabled,
            "path": str(self.folder(key)),
            "receipts": receipts,
            "alert": self.alerts.get(key, ""),
            "running": key in self.tasks and not self.tasks[key][0].done(),
        }

    async def start(self):
        for row in await asyncio.to_thread(self.libraries.list):
            if not row.get("broken"):
                key = row["id"]
                with self.libraries.open(key) as db:
                    if available(db):
                        self._spawn(key)

    def _spawn(self, key):
        stop = asyncio.Event()
        self.tasks[key] = (asyncio.create_task(self._watch(key, stop)), stop)

    async def shutdown(self):
        for task, stop in self.tasks.values():
            stop.set()
        await asyncio.gather(*(t for t, _ in self.tasks.values()), return_exceptions=True)
        self.tasks.clear()

    async def toggle(self, key, enabled):
        ensure(type(enabled) is bool, "请指定开启或关闭")
        async with self.switch:
            if enabled:
                self.setup(key)

            def change():
                with self.libraries.open(key, write=True) as db:
                    db.execute("UPDATE inbox SET enabled=?", (int(enabled),))
                    event(db, "inbox")

            await asyncio.to_thread(change)
            if key in self.tasks:
                task, stop = self.tasks.pop(key)
                stop.set()
                await task
            self.alerts.pop(key, None)
            if enabled:
                self._spawn(key)
            self.pulse.notify(key)
            return await asyncio.to_thread(self.status, key)

    async def _watch(self, key, stop):
        try:
            folder = self.setup(key)
            full = 0
            async for changes in awatch(
                folder,
                recursive=False,
                debounce=240,
                step=60,
                rust_timeout=700,
                stop_event=stop,
                yield_on_timeout=True,
                watch_filter=None,
            ):
                if stop.is_set():
                    return
                if time.monotonic() >= full:
                    selected = None
                    full = time.monotonic() + 15
                elif changes:
                    selected = {Path(p).name for _, p in changes}
                else:
                    continue
                await self._scan(key, folder, selected, stop)
        except OSError, sqlite3.Error, ValueError, RuntimeError:
            self.alerts[key] = "收件夹无法继续接收，请检查目录和空间后重新开启。"
            self.pulse.notify(key)

    def _collect(self, key, folder, selected):
        ensure(trusted_path(folder), "收件夹路径已改变")
        with self.libraries.open(key) as db:
            previous = {
                r["name"]: r["signature"] for r in db.execute("SELECT name,signature FROM receipts")
            }
        changes = {}
        for path in folder.iterdir():
            if selected is not None and path.name not in selected:
                continue
            if path.name.startswith((".", "~")) or path.suffix.lower() not in ACCEPT:
                continue
            with suppress(OSError):
                st = path.lstat()
                if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or not trusted_path(path):
                    continue
                sig = signature(st)
                if previous.get(path.name) != sig or selected:
                    changes[path] = sig
        return changes

    async def _scan(self, key, folder, selected, stop):
        changes = await asyncio.to_thread(self._collect, key, folder, selected)
        if not changes:
            return
        # 先等写入稳定，再核对打开前、读取中、提交前三次状态。
        await asyncio.sleep(0.32)
        for path, sig in changes.items():
            if stop.is_set():
                return
            try:
                if await asyncio.to_thread(self._process, key, path, sig):
                    self.pulse.notify(key)
            except FileNotFoundError, PermissionError:
                # 其他应用仍占用文件。下一次事件或定期对账会重试。
                continue

    def _process(self, key, path, sig):
        st = path.lstat()
        if (
            not stat.S_ISREG(st.st_mode)
            or sig != signature(st)
            or st.st_nlink != 1
            or not trusted_path(path)
        ):
            return False
        maximum = MAX_FILE if path.suffix.lower() == ".zip" else MAX_TEXT
        plan = None
        if st.st_size > maximum:
            state, reason = "failed", "文件超过自动接收上限，请手动检查。"
        else:
            with path.open("rb") as handle:
                stat_now = os.fstat(handle.fileno())
                if sig != signature(stat_now) or stat_now.st_nlink != 1:
                    return False
                data = handle.read(maximum + 1)
                if len(data) != st.st_size or sig != signature(os.fstat(handle.fileno())):
                    return False
            with self.libraries.open(key) as db:
                if not available(db):
                    return False
                plan = intake.preview(db, key, [(path.name, data)], SOURCE)
            report = plan.preview
            if report["summary"]["errors"]:
                state, reason = "failed", report["files"][0].get("error", "请检查文件格式")
            elif not report["valid"]:
                state, reason = "same", "原件已收过，未改动当前版本"
            else:
                counts = report["summary"]
                state = "review" if counts["blocked"] else "ok"
                reason = f"新增 {counts['assets']} 份，更新 {counts['versions']} 份"
                if counts["blocked"]:
                    reason += f"，待核对 {counts['blocked']} 份"
        try:
            with self.libraries.open(key, write=True) as db:
                if not available(db) or sig != signature(path.lstat()):
                    return False
                prior = db.execute("SELECT * FROM receipts WHERE name=?", (path.name,)).fetchone()
                if prior and prior["signature"] == sig and state == "same":
                    return False
                if plan and plan.preview["valid"]:
                    intake.commit(db, plan)
                db.execute(
                    "INSERT OR REPLACE INTO receipts VALUES(?,?,?,?,?)",
                    (path.name, sig, now(), state, reason),
                )
                event(db, "receipt")
            return True
        except Problem as exc:
            if exc.status != 409:
                raise
            return False
