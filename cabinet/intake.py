"""两步导入。预检不写主库，确认时重新核对版本，整批只提交一次。"""

import zlib
from dataclasses import dataclass
from threading import Lock
from time import monotonic
from uuid import uuid4

from prototype.readers import digest, encode

from .assets import FILES, reindex, revision
from .core import ensure, event, identity, label, latest, lookup, now, stringify, update
from .formats import (
    BAD_INPUT,
    MAX_BATCH,
    MAX_EXPAND,
    MAX_FILE,
    MAX_ITEMS,
    MIB,
    identify,
    normalized_error,
    parse,
    projected,
)


@dataclass
class Intake:
    key: str
    rev: int
    source: str
    project: str
    mode: str
    entries: list
    preview: dict
    size: int
    expires: float
    cite: str


class Queue:
    """限制跨窗口待确认内容的驻留时间和总量。"""

    def __init__(self):
        self._plans = {}
        self._guard = Lock()

    def expire(self):
        with self._guard:
            self._plans = {i: p for i, p in self._plans.items() if p.expires > monotonic()}

    def add(self, plan):
        self.expire()
        with self._guard:
            ensure(
                sum(p.size for p in self._plans.values()) + plan.size <= 512 * MIB
                and len(self._plans) < 20,
                "待确认批次太多，请先完成其他窗口的导入。",
                429,
            )
            key = uuid4().hex
            self._plans[key] = plan
            return key

    def take(self, library, ticket):
        self.expire()
        with self._guard:
            plan = self._plans.get(ticket)
            ensure(plan and plan.key == library, "预览已过期，请重新选择文件。", 409)
            return self._plans.pop(ticket)


def preview(db, key, files, source, project="", mode="auto", *, cite=""):
    source = label(source)
    project = label(project, 50, required=False)
    if cite:
        vid, _, node = cite.partition("#")
        target = db.execute(
            "SELECT 1 FROM versions v JOIN json_each(v.data,'$.nodes') j "
            "WHERE v.id=? AND json_extract(j.value,'$.id')=? AND "
            "json_extract(j.value,'$.role')!='structure'",
            (vid, node),
        ).fetchone()
        ensure(mode == "reflection" and target, "伙伴观察找不到对应消息。")
    ensure(1 <= len(files) <= 100, "一次可以选择 1 至 100 个文件")
    size = sum(len(data) for _, data in files)
    ensure(size <= MAX_BATCH, "单批上限 192 MiB，请分批导入。")
    entries, reports, seen, batches = [], [], {}, set()
    amounts = {"assets": 0, "versions": 0, "duplicates": 0, "blocked": 0, "files": 0, "errors": 0}
    for name, data in files:
        info = {"name": name, "size": len(data), "entries": [], "count": 0, "duplicate": False}
        reports.append(info)
        try:
            ensure(len(data) <= MAX_FILE, "单个文件超过 128 MiB。")
            sha = digest(data)
            bid = identity(name, source, mode, sha, cite) if cite else identity(name, source, mode, sha)
            if bid in batches or db.execute("SELECT 1 FROM batches WHERE id=?", (bid,)).fetchone():
                info["duplicate"] = True
                amounts["duplicates"] += 1
                continue
            docs = parse(name, data, mode)
            ensure(len(seen) + len(docs) <= MAX_ITEMS, "本批会话过多，请拆分。")
            items = []
            for doc in docs:
                aid, vid = identify(source, doc, cite)
                doc.update(id=vid, asset=aid, source=source, filename=name, cite=cite)
                size += len(encode(doc))
                ensure(size <= MAX_EXPAND + MAX_BATCH, "本批解析内容过大，请拆分。")
                new_asset = not db.execute("SELECT 1 FROM assets WHERE id=?", (aid,)).fetchone()
                existing = db.execute("SELECT 1 FROM versions WHERE id=?", (vid,)).fetchone()
                ensure(
                    aid not in seen or seen[aid] == vid,
                    "同批出现同一资料的不同版本，请按时间分批导入。",
                )
                new = not existing and aid not in seen
                seen[aid] = vid
                flag = "same" if not new else "new" if new_asset else "update"
                blocked = doc["kind"] not in FILES and not projected(doc)
                if new:
                    amounts["assets" if new_asset else "versions"] += 1
                    amounts["blocked"] += int(blocked)
                if len(info["entries"]) < 50:
                    info["entries"].append(
                        {
                            "title": doc["title"],
                            "platform": doc["platform"],
                            "kind": doc["kind"],
                            "status": flag,
                            "blocked": blocked,
                            "warnings": doc["warnings"],
                            "nodes": len(doc["nodes"]),
                            "visible": len(projected(doc)),
                        }
                    )
                items.append((new, doc))
            info["count"] = len(docs)
            entries.append((bid, name, sha, data, items))
            batches.add(bid)
            amounts["files"] += 1
        except BAD_INPUT + (zlib.error,) as exc:
            info["error"] = normalized_error(exc)
            amounts["errors"] += 1
    report = {
        "files": reports,
        "summary": amounts,
        "source": source,
        "project": project,
        "mode": mode,
        "valid": bool(entries) and not amounts["errors"],
    }
    return Intake(
        key, latest(db), source, project, mode, entries, report, size, monotonic() + 600, cite
    )


def commit(db, plan, at=None):
    ensure(plan.rev == latest(db), "预览后资料库发生了变化，请重新预览。", 409)
    ensure(plan.preview["valid"], "请先处理无法导入的文件。")
    at = at or now()
    changed = []
    for bid, name, sha, data, items in plan.entries:
        db.execute("INSERT OR IGNORE INTO blobs VALUES(?,?)", (sha, data))
        db.execute(
            "INSERT INTO batches VALUES(?,?,?,?,?,?,?)",
            (bid, name, plan.source, plan.mode, sha, at, plan.cite),
        )
        for new, doc in items:
            aid, vid = doc["asset"], doc["id"]
            if new:
                db.execute(
                    """INSERT OR IGNORE INTO assets(id,head,project,created,updated)
                           VALUES(?,?,?,?,?)""",
                    (aid, vid, plan.project, at, at),
                )
                db.execute(
                    """INSERT INTO versions(id,asset,platform,external,kind,title,data,created)
                           VALUES(?,?,?,?,?,?,?,?)""",
                    (
                        vid,
                        aid,
                        doc["platform"],
                        doc["external"],
                        doc["kind"],
                        doc["title"],
                        stringify(doc),
                        at,
                    ),
                )
                db.execute("UPDATE assets SET head=? WHERE id=?", (vid, aid))
                changed.append(aid)
            db.execute("INSERT INTO origins VALUES(?,?)", (vid, bid))
            if new:
                reindex(db, aid)
                update(db, aid, "import", at)
    event(db, "batch")
    return {
        "rev": latest(db),
        "selected": changed[0] if changed else None,
        "summary": plan.preview["summary"],
    }


def revise(db, key, aid, request):
    """库内编辑只追加本地文档版本。复用导入管线，保留来源、原件和历史引用。"""
    stamp = request.get("stamp")
    ensure(type(stamp) is int, "缺少编辑时的版本号")
    item = lookup(db, aid, stamp)
    doc, _ = revision(db, aid, item["head"])
    ensure(
        not item["archived"] and doc["kind"] == "document" and doc["platform"] == "文档",
        "只允许编辑已归档的普通文档",
    )
    body = request.get("body")
    ensure(isinstance(body, str) and body.strip() and len(body) <= 150000, "请填写 1 至 15 万字")
    ensure(body != doc["nodes"][0]["text"], "正文没有变化")
    plan = preview(db, key, [(doc["filename"], body.encode("utf-8"))], doc["source"], mode="revision")
    ensure(
        plan.preview["valid"] and plan.preview["summary"]["versions"] == 1,
        "正文与已有版本一致，请从“版本与来源”选择该版本。",
        409,
    )
    result = commit(db, plan)
    ensure(result["selected"] == aid, "文档来源发生变化，请重新核对。", 409)
    return result["rev"]
