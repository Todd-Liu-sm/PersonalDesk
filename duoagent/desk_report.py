"""只向明确关联的工作台任务报告进度。报告失败不重放模型请求。"""

import json
import os
import sqlite3
import subprocess
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path

import billing
from mcp_idle.verify import NODE, PROTOCOLS, hello, rpc

HOSTS = ("codex", "opencode", "dsh", "dsh-local", "claude-code", "claude-desktop", "trae")
ROOT = Path(__file__).resolve().parents[1]
HOME = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "PersonalDesk"
ENTRY = Path(os.getenv("DESK_MCP_ENTRY") or ROOT / "client/desk/dist/desk-mcp.cjs")
ERRORS = (
    OSError,
    ValueError,
    RuntimeError,
    subprocess.SubprocessError,
    sqlite3.Error,
    KeyError,
    TypeError,
)


@contextmanager
def client(host):
    """复用现有 stdio 客户端。工作台任务服务仍逐次检查调用端权限。"""
    if host not in HOSTS or not ENTRY.is_file() or not (HOME / "access-v1.json").is_file():
        raise ValueError("工作台未连接")
    with subprocess.Popen(
        [NODE, "--no-warnings", ENTRY, host, HOME],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ) as p:
        timer = threading.Timer(8, p.kill)
        timer.start()
        try:
            hello(p, PROTOCOLS[0])
            seq = 1

            def call(name, **args):
                nonlocal seq
                seq += 1
                row = rpc(p, seq, "tools/call", name="task_" + name, arguments=args)
                if row.get("isError"):
                    raise ValueError(row["content"][0]["text"])
                return json.loads(row["content"][0]["text"])

            yield call
        finally:
            try:
                p.stdin.close()
                p.wait(timeout=2)
            except OSError, subprocess.TimeoutExpired:
                p.kill()
            finally:
                timer.cancel()


def send(host, fields, state, event):
    try:
        with client(host) as call:
            call("report", **fields, state=state, request=fields["run"] + "-" + event)
        return True
    except ERRORS:
        return False


def start(task, parent, host, job, role, route):
    if not task:
        return None
    if not host or host not in HOSTS:
        raise ValueError("请用 --desk-host 指定实际调用客户端")
    try:
        task = str(uuid.UUID(task))
    except ValueError, TypeError, AttributeError:
        raise ValueError("请填写共享任务 UUID") from None
    fields = {
        "id": task,
        "run": "duo-auto-" + job,
        "title": f"DuoAgent · {role} · {route['harness']}",
        "model": route["model"],
    }
    if parent:
        fields["parent"] = parent
    if not send(host, fields, "running", "begin"):
        raise ValueError("无法关联共享任务，未发送模型请求。请核对连接、报告权限和父级编号")
    return host, fields


def finish(link, result, ticket):
    if not link:
        return {}
    host, fields = link
    fields = dict(fields, title=fields["title"] + f" · #{ticket}")
    usage = result.get("usage") or {}
    total = usage.get("total_tokens")
    if total is None and all(type(usage.get(k)) is int for k in ("prompt_tokens", "completion_tokens")):
        total = usage["prompt_tokens"] + usage["completion_tokens"]
    if type(total) is int and total >= 0:
        fields["tokens"] = total
    pending = result["status"] in ("ok", "rejected")
    linked = True
    if pending:
        try:
            with billing.transaction() as db:
                db.execute("""CREATE TABLE IF NOT EXISTS desk_links(
                    ticket INTEGER PRIMARY KEY,host TEXT NOT NULL,fields TEXT NOT NULL)""")
                db.execute("INSERT INTO desk_links VALUES(?,?,?)", (ticket, host, json.dumps(fields)))
        except ERRORS:
            linked = False
    sent = send(host, fields, "waiting" if pending else "failed", "end")
    return {"desk": {"run": fields["run"], "reported": sent, "linked": linked}}


def judged(ticket, accepted):
    try:
        with billing.transaction() as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='desk_links'").fetchone():
                return {}
            row = db.execute("SELECT host,fields FROM desk_links WHERE ticket=?", (ticket,)).fetchone()
        if not row:
            return {}
        fields = json.loads(row["fields"])
        # 允许总调度纠正已给出的验收结论。不会触发新的模型执行。
        sent = send(row["host"], fields, "done" if accepted else "failed", uuid.uuid4().hex)
        return {"desk": {"run": fields["run"], "reported": sent}}
    except ERRORS:
        return {"desk": {"reported": False}}
