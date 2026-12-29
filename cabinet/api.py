"""本机 UI 与受限客户端的入口。127.0.0.1 单进程，不使用账户 Cookie。"""

import asyncio
import secrets
import sqlite3
import tempfile
import zlib
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask

from . import (
    VERSION,
    access,
    assets,
    connector,
    continuity,
    intake,
    notes,
    preferences,
    sample,
    transfer,
)
from .core import DEFAULT, Libraries, Problem, ensure, latest
from .formats import BAD_INPUT, MAX_BATCH, MAX_FILE, MIB, normalized_error
from .inbox import Inbox
from .live import Pulse

STATIC = Path(__file__).resolve().parents[1] / "client" / "dist"
BAD_SOURCE = BAD_INPUT + (zlib.error,)


def fail(message, code=400):
    return JSONResponse({"detail": message}, status_code=code)


def token_from(request):
    value = request.headers.get("authorization", "")
    return value[7:] if value.startswith("Bearer ") else ""


def authorized(token, secret):
    return isinstance(token, str) and token.isascii() and secrets.compare_digest(token, secret)


def create_app(root, port, owner, stop=None, static=STATIC):
    lib = Libraries(root)
    origin = "http://127.0.0.1:" + str(port)
    waiting = intake.Queue()
    pulse = Pulse(lib)
    inbox = Inbox(lib, pulse)

    @asynccontextmanager
    async def lifespan(app):
        pulse.loop = asyncio.get_running_loop()
        await inbox.start()

        async def cleanup():
            while True:
                await asyncio.sleep(30)
                waiting.expire()

        task = asyncio.create_task(cleanup())
        try:
            yield
        finally:
            await inbox.shutdown()
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.libraries = lib
    app.state.pulse = pulse

    @app.middleware("http")
    async def guard(request: Request, call_next):
        headers = request.headers
        path = request.url.path
        if headers.get("host") != origin[7:] or headers.get("origin") not in (None, origin):
            return fail("仅接受本机管理器的请求", 403)
        if path.startswith("/api/") and not authorized(token_from(request), owner):
            return fail("请从本机启动器重新打开管理器", 401)
        if path.startswith("/v1/") and not token_from(request):
            return fail("此操作需要连接授权", 403)
        if request.method not in ("GET", "HEAD"):
            limit = 1 * MIB
            if path.endswith("/preview"):
                limit = MAX_BATCH + 2 * MIB
            if path == "/api/restore":
                limit = transfer.LIMIT + 2 * MIB
            length = headers.get("content-length", "0" if request.method == "DELETE" else "")
            if (
                not length.isdigit()
                or len(length) > 12
                or int(length) > limit
                or "transfer-encoding" in headers
            ):
                return fail("请求大小不符合当前限制，请分批操作。", 413)
        response = await call_next(request)
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "X-Frame-Options": "DENY",
                "Content-Security-Policy": (
                    "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                    "img-src 'self' blob: data:; font-src 'self'; connect-src 'self' ws://127.0.0.1:"
                    + str(port)
                    + "; base-uri 'none'; object-src 'none'; form-action 'none'; frame-ancestors 'none'"
                ),
            }
        )
        return response

    @app.exception_handler(Problem)
    async def problem_handler(request, exc):
        return fail(str(exc), exc.status)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        return fail("参数缺失或格式不正确。", 422)

    @app.exception_handler(sqlite3.Error)
    async def db_error(request, exc):
        return fail("资料库繁忙、存储空间不足或数据库异常。请保留原件并重试。", 503)

    @app.exception_handler(OSError)
    async def system_error(request, exc):
        return fail("本机文件操作失败，请检查目录权限和可用空间。", 503)

    @app.exception_handler(ValueError)
    @app.exception_handler(TypeError)
    @app.exception_handler(KeyError)
    async def invalid_input(request, exc):
        return fail("数据不完整或输入参数不正确。")

    def change(key, fn):
        with lib.open(key, write=True) as db:
            result = fn(db)
        pulse.notify(key)
        return result

    @app.get("/api/libraries")
    def libraries():
        return {"default": DEFAULT, "libraries": lib.list(), "version": VERSION, "path": str(lib.root)}

    @app.post("/api/library")
    def new_library(data: dict):
        if data.get("demo") is True:
            for current in lib.list():
                if current.get("demo") and current["name"] == "示例资料库":
                    return {"id": current["id"]}
            return {"id": sample.create(lib)}
        return {"id": lib.create(data.get("name"))}

    @app.post("/api/quit")
    def quit_app():
        if stop:
            pulse.loop.call_soon_threadsafe(stop)
        return {"ok": True}

    @app.get("/api/{key}/sharing")
    def sharing(key: str):
        with lib.open(key) as db:
            return continuity.dashboard(db, lib.root, key)

    @app.post("/api/{key}/sharing")
    def manage_sharing(key: str, data: dict):
        base = continuity.integration(lib.root, key)
        ensure(base, "该资料库没有绑定本机采集器")
        if data.get("op") == "pause":
            ensure(type(data.get("value")) is bool, "请选择暂停或恢复")
            marker = base / "follow-paused"
            if data["value"]:
                marker.touch()
            else:
                marker.unlink(missing_ok=True)
        elif data.get("op") == "preference":
            change(key, lambda db: preferences.update(db, base, key, data))
        elif data.get("op") == "priority":

            def prioritize(db):
                rows = continuity.project_rows(db, base, key)
                target = next((r for r in rows if r["id"] == data.get("id")), None)
                ensure(target and target["stamp"] == data.get("stamp"), "资料已更新，请刷新", 409)
                siblings = [r for r in rows if r["directory"] == target["directory"]]
                current = [r["id"] for r in siblings if r["priority"]]
                ensure(current == data.get("previous"), "接续顺序已变化，请刷新", 409)
                for row in siblings:
                    if row["priority"] or row == target:
                        assets.edit(
                            db,
                            row["id"],
                            {
                                "op": "priority",
                                "stamp": row["stamp"],
                                "value": row == target and not target["priority"],
                            },
                        )

            change(key, prioritize)
        else:
            raise Problem("未知共享操作")
        return sharing(key)

    @app.get("/api/{key}/screen")
    def screen(
        key: str,
        q: str = "",
        lane: str = "all",
        platform: str = "",
        project: str = "",
        kind: str = "",
        sort: str = "recent",
        offset: int = 0,
        limit: int = 60,
    ):
        with lib.open(key) as db:
            overview = assets.overview(db)
            return dict(
                overview,
                **assets.listing(
                    db,
                    q=q,
                    lane=lane,
                    platform=platform,
                    project=project,
                    kind=kind,
                    sort=sort,
                    offset=offset,
                    limit=limit,
                ),
            )

    @app.get("/api/{key}/detail/{aid}")
    def detail(key: str, aid: str, version: str | None = None):
        with lib.open(key) as db:
            return assets.detail(db, aid, version)

    @app.post("/api/{key}/edit/{aid}")
    def edit(key: str, aid: str, data: dict):
        if data.get("op") == "revise":
            return {"rev": change(key, lambda db: intake.revise(db, key, aid, data))}
        return {"rev": change(key, lambda db: assets.edit(db, aid, data))}

    @app.post("/api/{key}/record/{aid}")
    def record(key: str, aid: str, data: dict):
        if data.get("op") in ("accept", "dismiss", "withdraw"):
            return {"rev": change(key, lambda db: notes.resolve(db, aid, data))}
        ensure(data.get("op", "write") == "write", "未知记录操作")
        return change(key, lambda db: notes.write(db, aid, data))

    @app.post("/api/{key}/preview")
    async def prepare(key: str, request: Request):
        async with request.form(max_files=100, max_fields=4, max_part_size=16384) as form:
            ensure(form.get("mode") != "revision", "库内编辑请使用正文编辑入口。")
            files = []
            for part in form.getlist("files"):
                ensure(
                    getattr(part, "filename", None) and part.size is not None and part.size <= MAX_FILE,
                    "单文件上限 128 MiB，请检查文件名和体积。",
                )
                files.append((part.filename, await part.read()))

            def work():
                with lib.open(key) as db:
                    plan = intake.preview(
                        db,
                        key,
                        files,
                        form.get("source"),
                        form.get("project", ""),
                        form.get("mode", "auto"),
                    )
                return dict(plan.preview, ticket=waiting.add(plan) if plan.preview["valid"] else None)

            return await asyncio.to_thread(work)

    @app.post("/api/{key}/import")
    def apply_import(key: str, data: dict):
        plan = waiting.take(key, data.get("ticket"))
        if data.get("cancel") is True:
            return {"cancelled": True}
        return change(key, lambda db: intake.commit(db, plan))

    @app.get("/api/{key}/original/{batch}")
    def original(key: str, batch: str, member: int | None = None):
        with lib.open(key) as db:
            try:
                name, payload = assets.raw_file(db, batch, member)
            except BAD_SOURCE as error:
                raise Problem(normalized_error(error)) from None
        return Response(
            payload,
            media_type="application/octet-stream",
            headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(name, safe="")},
        )

    @app.get("/api/{key}/export")
    def export(key: str):
        working = tempfile.TemporaryDirectory(prefix="cy-send-")
        try:
            output = Path(working.name) / "cangye.zip"
            transfer.export_package(lib, key, output)
            return FileResponse(
                output,
                media_type="application/zip",
                filename="cangye.zip",
                background=BackgroundTask(working.cleanup),
            )
        except Exception:
            working.cleanup()
            raise

    @app.post("/api/restore")
    async def restore(request: Request):
        async with request.form(max_files=1, max_fields=2, max_part_size=4096) as form:
            package = form.get("file")
            ensure(
                getattr(package, "filename", None)
                and package.size is not None
                and package.size <= transfer.LIMIT,
                "请选择完整的藏页 ZIP 迁移包。",
            )
            try:
                return await asyncio.to_thread(
                    transfer.restore_package, lib, package.file, form.get("name")
                )
            except Problem:
                raise
            except BAD_SOURCE + (sqlite3.IntegrityError,) as exc:
                raise Problem("恢复未完成。请核对迁移包类型、原件和清单。") from exc

    @app.get("/api/{key}/grants")
    def get_grants(key: str):
        with lib.open(key) as db:
            return {"items": access.grants(db), "rev": latest(db)}

    @app.get("/api/{key}/inbox")
    def get_inbox(key: str):
        return inbox.status(key)

    @app.post("/api/{key}/inbox")
    async def set_inbox(key: str, data: dict):
        return await inbox.toggle(key, data.get("enabled"))

    @app.post("/api/{key}/grants")
    def issue(key: str, data: dict):
        issued = change(key, lambda db: access.issue(db, data))
        return {
            "id": issued["id"],
            "config": connector.config(lib.root, key, issued["token"], data.get("annotate") is True),
        }

    @app.delete("/api/{key}/grants/{gid}")
    def revoke(key: str, gid: str):
        return {"rev": change(key, lambda db: access.revoke(db, gid))}

    @app.post("/v1/{key}/{op}")
    async def invoke(request: Request, key: str, op: str, data: dict):
        token = token_from(request)

        def work():
            def do(db):
                return access.call(db, token, op, data)

            if op == "propose_note":
                return change(key, do)
            with lib.open(key) as db:
                return do(db)

        if op != "changes":
            return await asyncio.to_thread(work)
        wait = access.integer(data.get("wait", 0), 20)
        deadline = asyncio.get_running_loop().time() + wait
        with pulse.listen(key) as flag:
            while True:
                flag.clear()
                result = await asyncio.to_thread(work)
                remaining = deadline - asyncio.get_running_loop().time()
                if result["changed"] or remaining <= 0:
                    return result
                try:
                    await asyncio.wait_for(flag.wait(), remaining)
                except TimeoutError:
                    return await asyncio.to_thread(work)

    @app.websocket("/live/{key}")
    async def live(ws: WebSocket, key: str):
        if ws.headers.get("host") != origin[7:] or ws.headers.get("origin") != origin:
            await ws.close(code=1008)
            return
        await ws.accept()
        try:
            msg = await asyncio.wait_for(ws.receive_json(), 5)
            if not isinstance(msg, dict) or not authorized(msg.get("token"), owner):
                await ws.close(code=1008)
                return
            await pulse.stream(ws, key)
        except WebSocketDisconnect, RuntimeError, TimeoutError, ValueError:
            with suppress(RuntimeError, WebSocketDisconnect):
                await ws.close(code=1008)

    if static and static.is_dir():
        app.mount("/", StaticFiles(directory=str(static), html=True), name="client")
    return app
