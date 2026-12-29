"""来源适配器。只展示可识别的正文，未展示的字段仍在原件里。"""
import hashlib
import io
import json
from pathlib import Path
from zipfile import ZipFile

MAX_FILE = 32 * 1024 * 1024
MAX_UNPACKED = 96 * 1024 * 1024
KINDS = {"SOUL.MD": "persona", "USER.MD": "profile", "MEMORY.MD": "memory"}
DOC_ROLES = {"persona": "persona", "profile": "profile", "memory": "memory",
             "reflection": "companion", "document": "document"}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def obj(value):
    require(isinstance(value, dict), "应为 JSON 对象")
    return value


def array(value):
    require(isinstance(value, list), "应为数组")
    return value


def uid(value):
    require(type(value) in (int, str) and str(value).strip(), "缺少有效来源 ID")
    return str(value)


def checked_zip(z):
    entries = [i for i in z.infolist() if not i.is_dir()]
    require(len(entries) <= 4096 and sum(i.file_size for i in entries) <= MAX_UNPACKED,
            "压缩包超过小样限额")
    names = {i.filename for i in entries}
    require(len(names) == len(entries), "压缩包内部存在同名记录")
    require(all(not i.flag_bits & 1 for i in entries), "不支持加密压缩包")
    return names


def node(key, parent, role, body, **other):
    return {"id": uid(key), "parent": None if parent is None else uid(parent),
            "role": str(role), "text": body, **other}


def selected(nodes, marker):
    """只信任能回溯至根的明确标记。未知路径仍能在完整档案中手动查看。"""
    lookup = {m["id"]: m["parent"] for m in nodes}
    require(len(lookup) == len(nodes), "发现重复的消息 ID")
    if marker is None:
        return [], "来源未标明当前分支"
    path, seen = [], set()
    current = uid(marker)
    while current is not None:
        if current in seen or current not in lookup:
            return [], "分支标记无效、父节点缺失或形成循环"
        seen.add(current)
        path.append(current)
        current = lookup[current]
    return path[::-1], ""


def conversation(platform, raw):
    title = raw.get("title") or raw.get("name") or "未命名对话"
    notes, rows, marker = [], [], None
    if platform == "DeepSeek":
        key = uid(raw.get("id"))
        marker = raw.get("current_message_id")
        for entry in array(raw.get("messages")):
            m = obj(entry)
            require("parent_id" in m and m.get("role") in ("USER", "ASSISTANT"),
                    "DeepSeek 消息缺少父节点字段或角色不受支持")
            parts = [obj(x) for x in array(m.get("fragments"))]
            texts = [str(p["content"]) for p in parts
                     if p.get("type") in ("REQUEST", "RESPONSE") and isinstance(p.get("content"), str)]
            if len(parts) != len(texts):
                notes.append("仅展示问答正文，其他片段请查原件")
            role = str(m.get("role", "unknown")).lower()
            rows.append(node(m.get("id"), m.get("parent_id"), role, "\n".join(texts),
                             status=str(m.get("status", ""))))
    elif platform == "ChatGPT":
        key = uid(raw.get("conversation_id") or raw.get("id"))
        marker = raw.get("current_node")
        for mid, data in obj(raw.get("mapping")).items():
            item = obj(data)
            require("parent" in item, "ChatGPT 节点缺少父节点字段")
            if item.get("message") is None:
                rows.append(node(mid, item.get("parent"), "structure", ""))
                continue
            m = obj(item["message"])
            role = obj(m.get("author", {})).get("role", "unknown")
            meta = m.get("metadata") or {}
            if obj(meta).get("is_visually_hidden_from_conversation") or meta.get("is_user_system_message"):
                role = "structure"
                notes.append("隐藏上下文仅保留在原件")
            parts = obj(m.get("content", {})).get("parts", [])
            texts = [p for p in array(parts) if isinstance(p, str)]
            if len(texts) != len(parts) or not texts:
                notes.append("部分消息含非文本或没有正文，请查原件")
            rows.append(node(mid, item.get("parent"), role, "\n".join(texts)))
    else:
        raise ValueError("未知平台")
    require(rows, "空会话")
    path, warning = selected(rows, marker)
    if warning:
        notes.append(warning)
    return dict(platform=platform, external=key, title=str(title), kind="chat",
                nodes=rows, path=path, warnings=sorted(set(notes)), fingerprint=digest(encode(raw)))


def dsh_session(data):
    """DSH v4 的一条根会话时间线。只取追加的真人消息和助手文本。"""
    lines = iter(data.decode("utf-8-sig").split("\n"))
    header = obj(json.loads(next(lines)))
    require(header.get("type")=="session" and header.get("version")==4, "仅支持 DSH v4 日志")
    key = uid(header.get("id"))
    title, nodes, last = "DSH 会话", [], -1
    for line in lines:
        if not line.strip():
            continue
        event = obj(json.loads(line))
        seq, kind = event.get("seq"), event.get("type")
        require(type(seq) is int and seq>last, "DSH 事件序号重复或乱序")
        last = seq
        if kind=="session/title":
            title = str(obj(event["data"])["title"]) or title
        if kind not in ("user/message","assistant/message") or event.get("surfaceOp")!="append":
            continue
        body = obj(event["data"])
        if kind=="user/message":
            if obj(body.get("source",{})).get("kind")!="user":
                continue
            role, message = "user", body
        else:
            role, message = "assistant", obj(body["message"])
        require(message.get("role")==role, "DSH 消息角色不一致")
        parts = [obj(p) for p in array(message["content"])]
        texts = [p["text"] for p in parts if p.get("type")=="text" and isinstance(p.get("text"),str)]
        if any(texts):
            nodes.append(node(seq,nodes[-1]["id"] if nodes else None,role,"\n".join(texts)))
    require(nodes, "DSH 根会话没有支持的问答正文")
    return dict(platform="DSH",external=key,title=title,kind="chat",nodes=nodes,
                path=[m["id"] for m in nodes],fingerprint=digest(data),
                warnings=["仅展示根会话追加的真人和助手文本。工具、注入内容、附件及子会话请查原件。"])


def archive_zip(payload):
    # 只按索引读取指定条目，不释放 ZIP 路径到文件系统。
    with ZipFile(io.BytesIO(payload)) as z:
        names = checked_zip(z)
        if "session.v4.jsonl" in names:
            require("chat_session_index.json" not in names,"压缩包含混合来源，需分开导入")
            yield dsh_session(z.read("session.v4.jsonl"))
            return
        require({"manifest.json","chat_session_index.json"} <= names, "缺少 DeepSeek v3 清单或索引")
        require(obj(json.loads(z.read("manifest.json"))).get("export_format_version") == 3,
                "仅支持 DeepSeek v3 导出")
        items = array(json.loads(z.read("chat_session_index.json")))
        chosen = set()
        for item in items:
            key = uid(obj(item).get("id"))
            name = f"chat_sessions/{key}.json"
            require(name in names and name not in chosen, "索引包含缺失或重复的会话")
            chosen.add(name)
            record = obj(json.loads(z.read(name)))
            require(uid(record.get("id")) == key, "索引与原件 ID 不符")
            yield conversation("DeepSeek", record)
        require(chosen == {n for n in names if n.startswith("chat_sessions/") and n.endswith(".json")
                           and n.count("/") == 1}, "存在未列在索引中的会话，未导入此包")


def read(name, data, kind="auto"):
    require(0 < len(data) <= MAX_FILE, "空文件或单文件超过 32 MiB")
    ext = Path(name).suffix.lower()
    if ext in (".md", ".txt"):
        text = data.decode("utf-8-sig")
        require(text.strip(), "空文档")
        if kind == "auto":
            kind = KINDS.get(name.upper(), "document")
        require(kind in DOC_ROLES, "不支持此文档类别")
        title = text.strip().splitlines()[0].lstrip("# ").strip()[:90] or name
        return [dict(platform="文档", external=name, title=title, kind=kind, warnings=[],
                     nodes=[node("text", None, DOC_ROLES[kind], text)], path=["text"],
                     fingerprint=digest(data))]
    require(kind == "auto", "只有文本资料可以指定文档类型")
    if ext == ".zip":
        results = list(archive_zip(data))
    elif ext == ".jsonl":
        results = [dsh_session(data)]
    elif ext == ".json":
        value = json.loads(data.decode("utf-8-sig"))
        items = value if isinstance(value, list) else [value]
        results = []
        for item in items:
            record = obj(item)
            if "mapping" in record:
                results.append(conversation("ChatGPT", record))
            elif "messages" in record and isinstance(record.get("messages"),list):
                results.append(conversation("DeepSeek", record))
            else:
                raise ValueError("没有识别到支持的对话树")
    else:
        raise ValueError("仅支持 Markdown、TXT、会话 JSON、DSH v4 日志或 DeepSeek v3 ZIP")
    keys = {(x["platform"],x["external"]) for x in results}
    require(results and len(keys)==len(results), "没有会话或同一包内有重复会话 ID")
    return results
