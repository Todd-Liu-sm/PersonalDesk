"""总控台只读摘要和自动分工开关。资料原文和其他客户端凭据均留在原处。"""

import csv
import json
import os
import subprocess
import tempfile
import threading
from pathlib import Path

import billing
import catalog
import footprint
import skills_local
import strategy
import timeline

BASE = Path(os.getenv("LOCALAPPDATA", Path.home() / "AppData/Local")) / "Cangye-Migration-01"
SAMPLE_LOCK = threading.Lock()
POLICY_LOCK = threading.Lock()
MCP_ROOT = Path.home() / ".duoagent/mcp-idle-v1"
SERVICES = ("context7", "fetch", "memory", "mysql", "playwright", "sequential-thinking")
INTERVALS = (15, 30, 45, 60, 90, 120, 300, 600, 1800)


def _running():
    # 仅主动刷新时核对入口进程，过滤客户端退出留下的状态文件。
    if os.name != "nt":
        return set()
    try:
        query = subprocess.run(
            [
                str(Path(os.environ["SystemRoot"]) / "System32/tasklist.exe"),
                "/FI",
                "IMAGENAME eq duo-mcp.exe",
                "/FO",
                "CSV",
                "/NH",
            ],
            timeout=5,
            check=True,
            capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except OSError, subprocess.SubprocessError:
        raise ValueError("未能读取服务状态，请稍后刷新") from None
    return {
        int(row[1])
        for row in csv.reader(query.stdout.decode("ascii", "ignore").splitlines())
        if len(row) > 1 and row[0].lower() == "duo-mcp.exe" and row[1].isdigit()
    }


def services():
    policy = catalog.read(MCP_ROOT / "policy.json")
    result = []
    for name in SERVICES:
        manifest = catalog.read(MCP_ROOT / (name + ".json"))
        if not manifest:
            continue
        seconds = policy.get(name, manifest.get("Idle"))
        if type(seconds) is not int or not 15 <= seconds <= 1800:
            seconds = manifest.get("Idle")
        result.append({"name": name, "seconds": seconds, "clients": [], "live": 0, "held": 0})
    by_name = {item["name"]: item for item in result}
    if result:
        for pid in _running():
            entry = catalog.read(MCP_ROOT / "status" / f"{pid}.json")
            client = entry.get("client")
            if entry.get("pid") != pid or client not in ("codex", "opencode", "dsh"):
                continue
            item = by_name.get(entry.get("name"))
            if item:
                item["clients"].append(client)
                item["live"] += bool(entry.get("worker"))
                item["held"] += entry.get("status") == "session"
    return {"items": result, "intervals": INTERVALS}


def idle(body):
    name, seconds = body.get("name"), body.get("seconds")
    if name not in SERVICES or type(seconds) is not int or seconds not in INTERVALS:
        raise ValueError("服务或释放时间无效")
    if not (MCP_ROOT / (name + ".json")).is_file():
        raise ValueError("本机未安装此服务")
    with POLICY_LOCK:
        path = MCP_ROOT / "policy.json"
        policy = catalog.read(path)
        if path.exists() and (not policy and path.read_bytes().strip() != b"{}"):
            raise ValueError("释放设置文件无法解析，已保留原文件")
        policy[name] = seconds
        with tempfile.NamedTemporaryFile(dir=MCP_ROOT, delete=False) as tmp:
            tmp.write(json.dumps(policy).encode())
        try:
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    return {"ok": True}


def library():
    raw = catalog.read(BASE / "capabilities.json")
    status = catalog.read(BASE / "follow-status.json")
    tools = raw.get("mcp", {})
    skills = raw.get("skills", {})
    return {
        "linked": bool(raw),
        "paused": (BASE / "follow-paused").exists(),
        "checked": status.get("checked"),
        "services": {k: v for k, v in tools.items() if isinstance(v, list)},
        "skills": {k: v.get("status", "") for k, v in skills.items() if isinstance(v, dict)},
        "guides": {role: name for role, (name, _) in skills_local.SKILLS.items()},
    }


def info():
    state = catalog.read()
    return dict(
        **timeline.recent(),
        library=library(),
        scan={
            k: state.get(k) for k in ("at", "public", "active", "new", "last", "inventory", "missing")
        },
        paused=(catalog.ROOT / "pause-discovery").exists(),
        disabled=sorted(strategy.disabled()),
    )


def change(body):
    via = body.get("via")
    pause = body.get("pause")
    if type(pause) is not bool:
        raise ValueError("需要明确的状态")
    if via == "scan":
        catalog.ROOT.mkdir(parents=True, exist_ok=True)
        flag = catalog.ROOT / "pause-discovery"
        if pause:
            flag.touch()
        else:
            flag.unlink(missing_ok=True)
    elif via in strategy.ROUTES:
        with billing.transaction() as db:
            strategy.preferences(db)
            if pause:
                db.execute("INSERT OR IGNORE INTO disabled VALUES(?)", (via,))
            else:
                db.execute("DELETE FROM disabled WHERE via=?", (via,))
    else:
        raise ValueError("未知来源")
    timeline.emit("control", via, "已暂停" if pause else "已恢复", via)
    return {"ok": True}


def memory():
    if not SAMPLE_LOCK.acquire(False):
        raise ValueError("正在采样，请稍候")
    try:
        return footprint.sample()
    finally:
        SAMPLE_LOCK.release()
