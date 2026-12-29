"""从本机已接入来源提取可见正文。与首次迁移使用相同的身份与凭据筛查规则。"""

import hashlib
import json
import os
import re
import sqlite3
import subprocess
import tempfile
from collections import Counter
from compression import zstd
from pathlib import Path

H = Path.home()
R = Path(os.environ["LOCALAPPDATA"]) / "Cangye"
S = Path(os.environ["LOCALAPPDATA"]) / "Cangye-Migration-01"

ROOT = Path(__file__).resolve().parents[1]
MAP = {}
PROJECTS = {}
USER_SPANS = {}
C = Counter()
SECRET = re.compile(
    r"""(?ix)-----BEGIN\s+[\w ]*PRIVATE\s+KEY|\bAuthorization\s*[:=]\s*["']?(?:bearer|basic)\s+\S+|(?:passw(?:or)?d|access[_-]?token|refresh[_-]?token|client[_-]?secret|api[_-]?key|CANGYE_GRANT|密码|密钥|口令|验证码)\s*["']?\s*[:=：]\s*["']?[^\s"'<>]{3,}|(?:https?://)[^/\s:@]+:[^/\s@]+@|(?:sk-[\w-]{16,}|gh[pousr]_[\w]{20,}|eyJ[\w-]+\.eyJ[\w-]+\.[\w-]+)|(?:cookie|set-cookie)\s*:\s*\S+"""
)
META = (
    "<environment_context>",
    "<permissions instructions>",
    "<app-context>",
    "# AGENTS.md instructions",
    "<subagent_notification>",
    "<system-reminder>",
    "<local-command",
    "<command-name>",
    "<turn_aborted",
    "<send_user_message_question_reply>",
    "<ide_opened_file>",
    "<ide_selection>",
    "<codex_delegation>",
)


def put(src, ident, data, name=None):
    if not data.strip():
        return
    key = hashlib.sha256((src + str(ident)).encode()).hexdigest()[:24]
    MAP[key] = (src, name or (src + "-" + key + ".md"), data)


def transcript(src, key, messages, cwd=None, modified=0):
    safe = []
    for role, body in messages:
        if not isinstance(body, str) or not body.strip() or body.lstrip().startswith(META):
            continue
        if SECRET.search(body) or re.search(
            r"<(?:system-reminder|environment_context|permissions instructions|app-context|INSTRUCTIONS)>|-----BEGIN [^-]+ KEY-----",
            body,
            re.IGNORECASE,
        ):
            C["filtered message"] += 1
            continue
        safe.append((role, body))
    if not safe:
        C[src + " empty"] += 1
        return
    title = next((b for r, b in safe if r == "user"), safe[0][1]).strip().splitlines()[0][:75]
    text = "# " + title + "\n\n" + src + " · 可见消息归档（按来源顺序，含历史发言）\n"
    spans = []
    for role, body in safe:
        text += "\n## " + ("用户" if role == "user" else "助手") + "\n\n"
        if role == "user":
            spans.append([len(text), len(body)])
        text += body + "\n"
    put(src, key, text.encode())
    ident = hashlib.sha256((src + str(key)).encode()).hexdigest()[:24]
    USER_SPANS[ident] = spans
    if cwd:
        PROJECTS[ident] = {
            "name": Path(cwd).name,
            "directory": hashlib.sha256(os.path.normcase(os.path.abspath(cwd)).encode()).hexdigest(),
            "modified": modified,
        }


def parts(c):
    if isinstance(c, str):
        return c
    return "\n".join(
        p["text"]
        for p in c or []
        if isinstance(p, dict)
        and p.get("type") in ("text", "input_text", "output_text")
        and isinstance(p.get("text"), str)
    )


def lines(p):
    with zstd.open(p, "rb") if p.suffix == ".zstd" else p.open("rb") as f:
        for b in f:
            try:
                yield json.loads(b)
            except ValueError, UnicodeError:
                C["invalid line"] += 1


def memory_files():
    # 显式限定摘要与项目记忆，排除原始日志、运行轨迹、配置和凭据说明。
    yield "Codex 记忆", H / ".codex/memories/memory_summary.md"
    for path in (H / ".claude/projects").glob("*/memory/*.md"):
        if not re.search(
            r"password|credential|secret|token|config|environment|密钥|密码|配置|日志",
            path.name,
            re.IGNORECASE,
        ):
            yield "Claude Code 记忆", path


def collect(changed):
    MAP.clear()
    PROJECTS.clear()
    USER_SPANS.clear()
    C.clear()
    if (S / "share-memories.enabled").is_file():
        for src, path in memory_files():
            if path.is_file() and changed(path):
                raw = path.read_bytes().decode("utf-8-sig")
                if re.search(
                    r"(?i)rollout_path|session_meta|<environment_context>|\.jsonl\b|密码|口令|password|[a-z]:[\\/]Windows[\\/]",
                    raw,
                ):
                    C["held memory"] += 1
                    continue
                key = str(path.relative_to(H))
                suffix = hashlib.sha256(key.encode()).hexdigest()[:12]
                put(src, key, raw.encode(), f"{path.stem}-{suffix}.md")
    for area in ("sessions", "archived_sessions"):
        for p in (H / ".codex" / area).rglob("*.jsonl"):
            if not changed(p):
                continue
            events = lines(p)
            head = next(events, {})
            sid = head.get("payload", {}).get("id")
            if not sid:
                continue
            msgs = []
            pending = []
            for x in events:
                v = x.get("payload") or {}
                t = v.get("type")
                if x.get("type") == "event_msg":
                    if t == "agent_message" and v.get("phase") != "commentary":
                        pending.append(v.get("message", ""))
                    if t in ("task_complete", "task_started", "turn_aborted"):
                        msgs.extend(("assistant", s) for s in pending)
                        pending = []
                if (
                    x.get("type") == "response_item"
                    and t == "message"
                    and v.get("role") in ("user", "assistant")
                    and v.get("phase") != "commentary"
                    and v.get("channel") not in ("analysis", "summary")
                    and v.get("recipient") in (None, "all")
                ):
                    body = parts(v.get("content"))
                    pending = [s for s in pending if s != body]
                    msgs.append((v["role"], body))
            transcript(
                "Codex",
                sid,
                msgs + [("assistant", s) for s in pending],
                head["payload"].get("cwd"),
                p.stat().st_mtime,
            )
    for p in (H / ".claude/projects").rglob("*.jsonl"):
        if not changed(p):
            continue
        msgs = []
        cwd = None
        for x in lines(p):
            cwd = cwd or x.get("cwd")
            m = x.get("message") or {}
            if not isinstance(m, dict) or x.get("isMeta") or x.get("isCompactSummary"):
                continue
            if x.get("type") in ("user", "assistant") and m.get("role") == x["type"]:
                msgs.append((x["type"], parts(m.get("content"))))
        transcript("Claude Code", p.stem, msgs, cwd, p.stat().st_mtime)
    for base in (H / ".dsh/sessions", Path(os.getenv("DESK_DSH_HOME") or H / ".dsh-local") / "sessions"):
        for p in sorted(base.rglob("*.zstd")):
            if not re.fullmatch(r"session(?:\.v[34])?\.jsonl\.zstd", p.name):
                continue
            if not changed(p):
                continue
            ev = lines(p)
            hdr = next(ev, {})
            sid = hdr.get("id")
            if not sid:
                continue
            msgs = []
            for x in ev:
                typ = x.get("type")
                d = x.get("data") or {}
                if x.get("surfaceOp") != "append":
                    continue
                if typ == "user/message" and (d.get("source") or {}).get("kind") == "user":
                    msgs.append(("user", parts(d.get("content"))))
                if typ == "assistant/message":
                    msgs.append(("assistant", parts((d.get("message") or {}).get("content"))))
            cwd = hdr.get("cwd")
            if not isinstance(cwd, str) or not os.path.isabs(cwd) or Path(cwd) == H:
                cwd = None
            transcript("DSH", sid, msgs, cwd, p.stat().st_mtime)
    p = H / ".local/share/opencode/opencode.db"
    if p.is_file() and changed(p):
        opencode(p)
    for key, (src, name, data) in list(MAP.items()):
        if SECRET.search(data.decode("utf-8-sig")):
            del MAP[key]
            C["held credential"] += 1


def scrub():
    if not MAP:
        return
    with tempfile.TemporaryDirectory(dir=S) as td:
        base = Path(td)
        scanner = ROOT / "build/secret-check/gitleaks.exe"
        for key, (_, _, data) in MAP.items():
            (base / (key + ".md")).write_bytes(data)
        for attempt in range(4):
            r = subprocess.run(
                [
                    scanner,
                    "dir",
                    "--no-banner",
                    "--redact=100",
                    "--ignore-gitleaks-allow",
                    "--report-format",
                    "json",
                    "--report-path",
                    "-",
                    str(base),
                ],
                capture_output=True,
                check=False,
                cwd=S,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if r.returncode == 0:
                return
            if r.returncode != 1:
                raise RuntimeError("凭据扫描未完成")
            flagged = {Path(row["File"]).stem for row in json.loads(r.stdout)}
            if not flagged or not flagged <= MAP.keys():
                raise ValueError("无法定位疑似凭据")
            for key in flagged:
                del MAP[key]
                (base / (key + ".md")).unlink()
                C["held credential"] += 1
        raise RuntimeError("扫描未通过")


def opencode(p):
    with sqlite3.connect(p.as_uri() + "?mode=ro", uri=True) as db:
        db.execute("BEGIN")
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        current = set()
        if {"session_v2", "session_message", "session_part"} <= tables:
            for sid, directory, modified in session_rows(db, "session_v2"):
                msgs = []
                for mid, role, data in db.execute(
                    "select id,type,data from session_message where session_id=? and type in ('user','assistant') order by seq,id",
                    (sid,),
                ):
                    msg = json.loads(data)
                    if role == "user":
                        body = msg.get("text")
                    else:
                        chunks = msg.get("content") or []
                        if not chunks:
                            chunks = [
                                json.loads(row[0])
                                for row in db.execute(
                                    "select data from session_part where session_id=? and message_id=? and type='text' order by ordinal",
                                    (sid, mid),
                                )
                            ]
                        body = "\n".join(
                            v["text"]
                            for v in chunks
                            if v.get("type") == "text"
                            and not v.get("synthetic")
                            and not v.get("ignored")
                            and isinstance(v.get("text"), str)
                        )
                    if body:
                        msgs.append((role, body))
                if msgs:
                    current.add(sid)
                    transcript("OpenCode", sid, msgs, directory, modified)
        if not {"session", "message", "part"} <= tables:
            return
        for sid, directory, modified in session_rows(db, "session"):
            if sid in current:
                continue
            msgs = []
            for role, tex in db.execute(
                """select json_extract(m.data,'$.role'),json_extract(p.data,'$.text') from message m join part p on m.id=p.message_id where m.session_id=? and json_extract(p.data,'$.type')='text' and not coalesce(json_extract(p.data,'$.synthetic'),0) and not coalesce(json_extract(p.data,'$.ignored'),0) order by m.time_created,m.id,p.id""",
                (sid,),
            ):
                if role in ("user", "assistant"):
                    msgs.append((role, tex))
            transcript("OpenCode", sid, msgs, directory, modified)


def session_rows(db, table):
    fields = {row[1] for row in db.execute(f"pragma table_info({table})")}
    if {"directory", "time_updated"} <= fields:
        return db.execute(f"select id,directory,time_updated/1000.0 from {table}")
    return db.execute(f"select id,null,0 from {table}")
