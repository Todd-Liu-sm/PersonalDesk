"""复用已验证的来源适配器。保留原件，只投影可证明来源的可见文本。"""

import json
import re
from io import BytesIO
from pathlib import PurePosixPath, PureWindowsPath
from zipfile import BadZipFile, ZipFile

from prototype import readers
from prototype.vault import projection

from .core import ensure, identity, label

MIB = 1024**2
MAX_FILE = 128 * MIB
MAX_BATCH = 192 * MIB
MAX_TEXT = 32 * MIB
MAX_EXPAND = 256 * MIB
MAX_MEMBERS = 16000
MAX_ITEMS = 15000
MODES = {"auto", "document", "persona", "profile", "memory", "reflection", "raw", "revision"}
BAD_INPUT = (
    ValueError,
    KeyError,
    TypeError,
    IndexError,
    OverflowError,
    BadZipFile,
    RecursionError,
    NotImplementedError,
    EOFError,
    RuntimeError,
)
IMAGES = {".png", ".jpeg", ".jpg", ".webp", ".gif"}


def filename(name):
    ensure(
        label(name, 240) == name
        and name not in (".", "..")
        and PureWindowsPath(name).name == name
        and not any(c in name for c in '/\\:*?"<>|')
        and not name.endswith("."),
        "请使用普通文件名",
    )
    return name


def normalized_error(error):
    if isinstance(error, UnicodeError):
        return "无法读取文字，请选择 UTF-8 编码文件或仅保留原件。"
    if isinstance(error, json.JSONDecodeError):
        return f"第 {error.lineno} 行不是完整 JSON，请检查导出是否结束。"
    if isinstance(error, ValueError):
        return str(error)[:220]
    return "无法解析文件，请检查来源格式，或选择仅保留原件。"


def zip_entries(z, budget=MAX_EXPAND, max_items=MAX_MEMBERS):
    entries = z.infolist()
    ensure(
        len(entries) <= max_items and sum(i.file_size for i in entries) <= budget,
        "文件数量或解压后大小超出限额，请分批导出。",
    )
    seen = set()
    for i in entries:
        ensure(not i.flag_bits & 1, "不支持加密 ZIP，请先在可信环境解密。")
        path = PurePosixPath(i.filename)
        ensure(
            not path.is_absolute()
            and ".." not in path.parts
            and "\\" not in i.filename
            and ":" not in i.filename
            and i.filename not in seen,
            "压缩包内含重名或异常路径",
        )
        seen.add(i.filename)
    return [i for i in entries if not i.is_dir()]


def zip_notes(data):
    with ZipFile(BytesIO(data)) as z:
        members = zip_entries(z)
        return [{"name": i.filename, "size": i.file_size} for i in members]


def zip_chats(data):
    with ZipFile(BytesIO(data)) as z:
        members = zip_entries(z)
        tables = [
            i for i in members if re.fullmatch(r"(?:[^/]+/)?conversations(?:-\d+)?\.json", i.filename)
        ]
        if not tables:
            return list(readers.archive_zip(data))
        ensure(
            not any(i.filename in ("chat_session_index.json", "session.v4.jsonl") for i in members),
            "含多种会话来源，请分开导入。",
        )
        out = []
        for part in tables:
            ensure(part.file_size <= MAX_TEXT, "会话 JSON 超过 32 MiB，请分包或仅保留原件。")
            items = readers.read("conversations.json", z.read(part))
            ensure(all(v["platform"] == "ChatGPT" for v in items), "导出包中存在未识别的会话")
            out.extend(items)
        if len(tables) != len(members):
            for item in out:
                item["warnings"].append("附加文件保存在原 ZIP，未推断会话与附件的对应关系。")
        return out


def codex_session(data):
    """同一轮优先使用 response_item，缺少回复时才用已展示的 event_msg。"""
    lines = (json.loads(line) for line in data.decode("utf-8-sig").splitlines() if line.strip())
    first = readers.obj(next(lines, {}))
    if first.get("type") == "session":
        return readers.dsh_session(data)
    ensure(first.get("type") == "session_meta", "仅支持 DSH v4 或 Codex 会话日志")
    external = readers.uid(readers.obj(first.get("payload")).get("id"))
    nodes, pending, warnings = [], [], ["仅展示会话问答。工具结果、环境信息和开发者指令留在原件。"]

    def emit(i, role, text, at):
        if not text.strip():
            return
        nodes.append(readers.node(f"line-{i}", nodes[-1]["id"] if nodes else None, role, text, at=at))

    def flush():
        for args in pending:
            emit(*args)
        if pending:
            warnings.append("个别回复来自可见消息事件，未找到完整回复记录。")
        pending.clear()

    for i, line in enumerate(lines, 2):
        kind = readers.obj(line).get("type")
        event = readers.obj(line.get("payload") or {})
        tag, at = event.get("type"), str(line.get("timestamp", ""))
        ensure(kind != "session_meta", "请将多个会话日志分开导入")
        if kind == "event_msg":
            if tag in ("task_started", "task_complete", "turn_aborted"):
                flush()
            elif tag == "agent_message" and isinstance(event.get("message"), str):
                pending.append((i, "assistant", event["message"], at))
            elif tag in ("thread_rolled_back", "rollback"):
                warnings.append("日志含回滚，需人工核对当前分支。")
            continue
        if (
            kind != "response_item"
            or tag != "message"
            or event.get("role") not in ("assistant", "user")
        ):
            continue
        role = event["role"]
        text = "\n".join(
            p["text"]
            for p in readers.array(event.get("content", []))
            if readers.obj(p).get("type") in ("input_text", "output_text")
            and isinstance(p.get("text"), str)
        )
        if role == "user":
            flush()
            if text.strip().startswith(
                (
                    "<environment_context>",
                    "<turn_aborted>",
                    "# AGENTS.md instructions",
                    "<permissions instructions>",
                    "<subagent_notification>",
                    "<app-context>",
                )
            ):
                continue
        elif text:
            pending[:] = [p for p in pending if p[2] != text]
        emit(i, role, text, at)
    flush()
    ensure(nodes, "日志中没有可展示的问答")
    title = next((v["text"].splitlines()[0][:80] for v in nodes if v["role"] == "user"), "Codex 会话")
    return {
        "platform": "Codex",
        "external": external,
        "title": title,
        "kind": "chat",
        "nodes": nodes,
        "path": [] if any("回滚" in s for s in warnings) else [v["id"] for v in nodes],
        "fingerprint": readers.digest(data),
        "warnings": list(dict.fromkeys(warnings)),
    }


def parse(name, data, mode="auto"):
    filename(name)
    ensure(mode in MODES and len(data) <= MAX_FILE, "单文件上限 128 MiB，请选择有效类型。")
    ext = PurePosixPath(name).suffix.lower()
    if mode == "raw" or (mode == "auto" and ext not in (".txt", ".md", ".json", ".jsonl", ".zip")):
        kind = "image" if ext in IMAGES else "file"
        return [
            {
                "platform": "本地文件",
                "kind": kind,
                "title": name,
                "external": name,
                "nodes": [],
                "path": [],
                "warnings": ["按原件保存，不为智能体提取正文。"],
                "fingerprint": readers.digest(data),
            }
        ]
    if ext == ".zip" and mode == "auto":
        result = zip_chats(data)
    elif ext == ".jsonl" and mode == "auto":
        ensure(len(data) <= MAX_TEXT, "单份日志最多 32 MiB")
        result = [codex_session(data)]
    else:
        result = readers.read(name, data, "document" if mode == "revision" else mode)
    keys = {(r["platform"], r["external"]) for r in result}
    ensure(0 < len(result) <= MAX_ITEMS and len(keys) == len(result), "会话过多、为空或含重复标识。")
    for r in result:
        ensure(len(r["nodes"]) <= 100000, "消息节点数量超出限额。")
        for m in r["nodes"]:
            ensure(len(m["id"]) <= 512 and "\0" not in m["id"], "消息标识异常")
            if m["role"] not in {
                "user",
                "assistant",
                "document",
                "persona",
                "profile",
                "memory",
                "companion",
            }:
                m["text"] = ""
        r["title"] = r["title"][:300]
    return result


def identify(source, entry, cite=""):
    aid = identity(source, entry["platform"], entry["kind"], entry["external"])
    return aid, identity(aid, entry["fingerprint"], cite)


def branch(doc, selected):
    if selected:
        path, note = readers.selected(doc["nodes"], selected)
        ensure(path, note)
        ensure(not any(m["parent"] == selected for m in doc["nodes"]), "只可选择完整分支的末条消息")
        return path
    return doc["path"]


def projected(doc, choice=None):
    view = dict(doc, path=branch(doc, choice))
    if not view["path"]:
        return []
    try:
        return projection(view)["messages"]
    except ValueError:
        return []
