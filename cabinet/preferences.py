"""从已筛查的本人发言提取项目偏好。判断与原始会话分开，永远保留出处。"""

import hashlib
import json
import re

from .core import ensure, identity
from .memory_policy import limited, scenes_for

INTENT = re.compile(
    r"(?:^|[，,]\s*)(我(?:一直|一般|更|比较)?(?:偏好|喜欢|习惯|希望|不希望|不喜欢)|以后|今后|从现在开始|默认|请记住|记住|每次|后续都|请默认|希望你|请?用(?:中文|英文|汉语|英语)(?:回答|回复|答复|交流))"
)
EXCLUDE = re.compile(
    r"本次|这一次|这次|今天|暂时|这回|假如|如果|例如|比如说|举例|示例|假设|能否|是否|可不可以|怎么|为什么|[?？<>]|https?://|[“”「」]"
)
SUBJECTS = {
    "回复语言": {"中文": r"中文|汉语", "英文": r"英文|英语"},
    "回复详略": {"简洁": r"简洁|简短|精简|简明", "详细": r"详细|详尽|展开说"},
    "回复语言风格": {"正式": r"正式|书面", "口语": r"口语|随和"},
    "决策方式": {
        "先询问": r"先(?:问我|征求我的意见|和我商量)",
        "自主决定": r"自主决策|自行决定|自己做决定|自己决定",
    },
}


def extract(message):
    if len(message) > 2400 or re.search(
        r"(?m)^\s*(?:>|#|~~~|\x60\x60\x60)|<[^>]+>|^.*(?:以下是|引用原文|对话记录)", message
    ):
        return
    for match in re.finditer(r"[^。！？!?；;\r\n]+[。！？!?；;]?", message):
        line = match[0].strip()
        intent = INTENT.search(line)
        if not 5 <= len(line) <= 180 or not intent or EXCLUDE.search(line) or limited(line):
            continue
        # 临时条件可能写在上一句，证据不完整时不推断为常设偏好。
        if match.start() and (
            limited(message[: match.start()])
            or not set(scenes_for(message[: match.start()])).issubset(scenes_for(line))
        ):
            continue
        if re.search("模式|场景|期间|只在|仅在|的时候|写作时|开会时|上课时", line) and not scenes_for(
            line
        ):
            continue
        offset = match.start() + match[0].index(line)
        subject, value = "其他偏好", line
        if not re.search(
            r"翻译|代码|文章|视频|文案|字幕|文档|小说|偶尔|有时|只在|仅在|的时候|假如|当.{1,10}时|对话中|这类|这项|这个任务",
            line,
        ):
            found = []
            for name, options in SUBJECTS.items():
                if name.startswith("回复") and not re.search(
                    r"回答|回复|交流|沟通|答复|和我说|对话", line
                ):
                    continue
                found.extend(
                    (name, label) for label, pattern in options.items() if re.search(pattern, line)
                )
            if len({name for name, _ in found}) == 1 and (
                len(found) > 1 or re.search("不|勿|别|禁止|避免", line)
            ):
                subject, value = found[0][0], None
            elif len(found) == 1:
                subject, value = found[0]
        persistent = bool(re.search("默认|以后|今后|从现在开始|一直|每次|偏好|习惯|喜欢|记住", line))
        yield subject, value, line, offset, persistent


def candidates(db, state, rows):
    files = state.get("files", {})
    for row in rows:
        ident = row["filename"].removesuffix(".md").rsplit("-", 1)[-1]
        file = files.get(ident)
        if not file or not file.get("user_spans") or file["name"] != [row["source"], row["filename"]]:
            continue
        # 只有与原始提取时完全一致的版本可以使用这些角色偏移。不能通过伪造 Markdown 标题冒充用户。
        body = db.execute(
            "SELECT json_extract(data,'$.nodes[0].text') FROM versions WHERE id=?", (row["head"],)
        ).fetchone()[0]
        if not isinstance(body, str) or hashlib.sha256(body.encode()).hexdigest() != file["sha"]:
            continue
        meta = state.get("projects", {}).get(ident, {})
        directory = meta.get("directory", "")
        for start, length in file["user_spans"]:
            for subject, value, text, offset, persistent in extract(body[start : start + length]):
                scope = directory or row["id"]
                group = identity(scope, subject, value if subject == "其他偏好" else "")
                scenes = scenes_for(text)
                if scenes:
                    group = identity(group, scenes)
                yield {
                    "scenes": scenes,
                    "group": group,
                    "subject": subject,
                    "value": value,
                    "text": text,
                    "persistent": persistent,
                    "directory": directory,
                    "project": meta.get("name") or "仅此会话",
                    "id": row["id"],
                    "version": row["head"],
                    "stamp": row["stamp"],
                    "filename": row["filename"],
                    "name": row["source"],
                    "offset": start + offset,
                    "key": identity(row["id"], start + offset, text),
                }


def decisions(base, key):
    path = base / "preference-choices.json"
    if not path.is_file():
        return {}
    data = json.loads(path.read_bytes())
    ensure(data["library"] == key, "偏好设置属于其他资料库")
    return data["choices"]


def resolve(db, state, rows, choices):
    buckets = {}
    for item in candidates(db, state, rows):
        buckets.setdefault(item["group"], []).append(item)
    for group, items in buckets.items():
        # 只用同一会话内的顺序推断更新。归档和文件修改时间不能推断跨端的先后。
        latest = {item["id"]: item for item in items}
        values = {item["value"] for item in latest.values()}
        # 相同对话可能被多个宿主导入。重复出现的同一句话只算一次。
        distinct = {re.sub(r"[\s。！!]+", "", item["text"]) for item in latest.values()}
        choice = choices.get(group)
        keys = sorted(item["key"] for item in items)
        revision = identity(keys, choice)
        for item in items:
            if choice == "mute":
                status = "已停用"
            elif choice:
                status = "已选用" if item["key"] == choice else "已搁置" if choice in keys else "待核对"
            elif latest[item["id"]] is not item:
                status = "历史说法"
            elif len(values) > 1:
                status = "有分歧"
            elif (
                item["value"] is None
                or item["subject"] == "其他偏好"
                or not item["directory"]
                or not item["persistent"]
                and len(distinct) < 2
            ):
                status = "待核对"
            else:
                status = "自动识别"
            yield {**item, "status": status, "revision": revision, "manual": bool(choice)}


def overview(db, base, key):
    if not base:
        return []
    path = base / "follow-state.json"
    if not path.is_file():
        return []
    state = json.loads(path.read_bytes())
    if state.get("library") != key:
        return []
    rows = db.execute("""SELECT a.id,a.head,a.stamp,s.source,s.filename FROM assets a
        JOIN searchable s ON s.asset=a.id JOIN versions v ON v.id=a.head
        WHERE a.archived=0 AND s.ready=1 AND v.kind='document' AND v.platform='文档' AND s.n=1""")
    items = list(resolve(db, state, rows, decisions(base, key)))
    order = ["有分歧", "待核对", "已选用", "自动识别", "历史说法", "已搁置", "已停用"]
    return sorted(items, key=lambda x: (order.index(x["status"]), x["project"], x["group"]))


def update(db, base, key, request):
    item = next((v for v in overview(db, base, key) if v["key"] == request.get("key")), None)
    ensure(item and item["revision"] == request.get("revision"), "偏好已变化，请刷新后核对", 409)
    ensure(item["directory"], "这段会话没有可核对的项目目录")
    choices = decisions(base, key)
    action = request.get("action")
    ensure(action in ("use", "mute", "reset"), "请选择有效的偏好操作")
    if action == "reset":
        choices.pop(item["group"], None)
    else:
        choices[item["group"]] = item["key"] if action == "use" else "mute"
    path = base / "preference-choices.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"library": key, "choices": choices}), encoding="utf8")
    tmp.replace(path)
