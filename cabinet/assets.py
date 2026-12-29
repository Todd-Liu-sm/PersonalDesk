"""当前视图、版本、证据、收藏和项目。可重建的检索表不进入迁移包。"""

import json
from io import BytesIO
from pathlib import PurePosixPath
from zipfile import ZipFile

from prototype.readers import digest

from .continuity import PRIORITY
from .core import ensure, label, latest, lookup, stringify, update
from .formats import MAX_FILE, branch, projected, zip_entries, zip_notes

FILES = {"image", "file"}


def revision(db, aid, vid):
    version = db.execute("SELECT * FROM versions WHERE asset=? AND id=?", (aid, vid)).fetchone()
    ensure(version, "版本不属于这份资料", 404)
    return json.loads(version["data"]), version["branch"]


def records(db, aid, version, visible):
    items = []
    for row in db.execute("SELECT * FROM records WHERE asset=? ORDER BY seq DESC", (aid,)):
        item = dict(row)
        item["effective"] = (
            row["state"] == "active"
            and row["version"] == version
            and (not row["node"] or row["node"] in visible)
        )
        items.append(item)
    return items


def origins(db, vid):
    return [
        dict(row)
        for row in db.execute(
            """SELECT b.*,length(bl.payload) size FROM origins o
           JOIN batches b ON b.id=o.batch JOIN blobs bl ON bl.hash=b.sha
           WHERE o.version=? ORDER BY b.rowid""",
            (vid,),
        )
    ]


def reindex(db, aid):
    info = lookup(db, aid)
    doc, choice = revision(db, aid, info["head"])
    messages = projected(doc, choice)
    visible = {m["id"] for m in messages}
    facts = records(db, aid, info["head"], visible)
    text = "\n".join(m["text"] for m in messages)
    source = origins(db, info["head"])[0]
    check = []
    if not messages and doc["kind"] not in FILES:
        check.append("当前分支不明或无可读正文")
    if any(r["state"] == "pending" for r in facts):
        check.append("有待核对的提议")
    if any(r["state"] == "active" and not r["effective"] for r in facts):
        check.append("有记录引用其他版本或分支")
    if doc["kind"] in ("profile", "persona", "memory", "reflection"):
        checktext = "导入摘记，未经本人确认。"
    else:
        checktext = ""
    text += "\n" + "\n".join(r["body"] for r in facts if r["effective"])
    summary = " ".join(text[:300].split())[:140] or checktext or (check[0] if check else "仅保存原件")
    title = info["alias"] or doc["title"]
    db.execute(
        "DELETE FROM fulltext WHERE rowid IN (SELECT rowid FROM searchable WHERE asset=?)", (aid,)
    )
    record = db.execute(
        """INSERT OR REPLACE INTO searchable VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (
            aid,
            title,
            summary,
            text,
            int(bool(messages)),
            len(messages),
            int(bool(check)),
            source["source"],
            source["name"],
            " · ".join(check),
        ),
    )
    terms = "\n".join([title, text, source["name"], info["tags"], info["project"], source["source"]])
    db.execute(
        "INSERT INTO fulltext(rowid,terms) VALUES(?,?)",
        (record.lastrowid, terms.lower().replace("\x00", " ")),
    )


BASE = """SELECT a.*, s.title,s.summary,s.n,s.source,s.filename,s.ready,s.needs_check,s.reason,
        v.kind,v.platform,v.seq sortid,(SELECT count(*) FROM versions WHERE asset=a.id) version_count
        FROM assets a JOIN searchable s ON a.id=s.asset JOIN versions v ON a.head=v.id"""


def public(row):
    item = dict(row)
    item["tags"] = json.loads(item["tags"])
    return item


def listing(
    db, *, q="", lane="all", platform="", project="", kind="", sort="recent", offset=0, limit=60
):
    ensure(0 <= offset and 1 <= limit <= 200 and len(q) <= 180, "分页范围或检索词不正确")
    clauses = ["a.archived=?"]
    params = [int(lane == "trash")]
    if lane == "star":
        clauses.append("a.favorite=1")
    if lane == "review":
        clauses.append("s.needs_check=1")
    for col, arg in (("a.project", project), ("v.platform", platform), ("v.kind", kind)):
        if arg:
            clauses.append(col + "=?")
            params.append(arg)
    if q.strip():
        # 阶段 0 的短词对照。至少三个字时先用 SQLite 的三元索引缩小候选，
        # 短词直接核对原文，防止“学习、记忆”在中文文本里漏检。
        value = q.strip().lower()
        ensure("\x00" not in value, "搜索词包含无效字符")
        if len(value) >= 3:
            clauses.append("s.rowid IN (SELECT rowid FROM fulltext WHERE fulltext MATCH ?)")
            params.append('"' + value.replace('"', '""') + '"')
        clauses.append("""(instr(fold(s.title),?) OR instr(fold(s.body),?) OR instr(fold(s.filename),?)
                       OR instr(fold(a.tags),?) OR instr(fold(a.project),?) OR instr(fold(s.source),?))""")
        params += [value] * 6
    where = " WHERE " + " AND ".join(clauses)
    order = {
        "recent": "a.updated DESC,v.seq DESC",
        "old": "a.updated,v.seq",
        "name": "s.title COLLATE NOCASE,v.seq",
        "created": "a.created DESC,v.seq DESC",
    }.get(sort, "a.updated DESC,v.seq DESC")
    rows = db.execute(
        BASE + where + " ORDER BY " + order + " LIMIT ? OFFSET ?", [*params, limit, offset]
    )
    items = [public(row) for row in rows]
    if q.strip():
        for item in items:
            body = db.execute("SELECT body FROM searchable WHERE asset=?", (item["id"],)).fetchone()[0]
            pos = body.lower().find(value)
            if pos >= 0:
                item["summary"] = ("…" if pos > 20 else "") + " ".join(
                    body[max(0, pos - 20) : pos + 120].split()
                )
    count = db.execute("SELECT count(*) FROM (" + BASE + where + ")", params).fetchone()[0]
    return {"items": items, "total": count, "rev": latest(db), "offset": offset}


def overview(db):
    counts = dict(
        db.execute("""SELECT count(*) total, coalesce(sum(a.favorite),0) favorites,
            coalesce(sum(s.needs_check),0) review FROM assets a JOIN searchable s ON a.id=s.asset
            WHERE NOT a.archived""").fetchone()
    )
    counts["trash"] = db.execute("SELECT count(*) FROM assets WHERE archived=1").fetchone()[0]
    counts["failed"] = db.execute("SELECT count(*) FROM receipts WHERE state='failed'").fetchone()[0]
    counts["inbox"] = bool(db.execute("SELECT enabled FROM inbox").fetchone()[0])
    for table in ("versions", "records", "blobs", "batches"):
        counts[table] = db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
    counts["bytes"] = db.execute("SELECT coalesce(sum(length(payload)),0) FROM blobs").fetchone()[0]
    groups = {}
    for col in ("platform", "project", "kind"):
        groups[col] = [
            dict(row)
            for row in db.execute(
                f"""SELECT {col} name,count(*) n FROM assets a JOIN versions v ON v.id=a.head
            WHERE a.archived=0 AND {col}!='' GROUP BY {col} ORDER BY n DESC,name"""
            )
        ]
    return {
        "rev": latest(db),
        "counts": counts,
        "groups": groups,
        "library": dict(db.execute("SELECT * FROM library").fetchone()),
    }


def detail(db, aid, vid=None):
    base = db.execute(BASE + " WHERE a.id=?", (aid,)).fetchone()
    ensure(base, "未找到资料", 404)
    info = public(base)
    vid = vid or info["head"]
    doc, choice = revision(db, aid, vid)
    active = branch(doc, choice)
    messages = projected(doc, choice)
    versions = [
        dict(row)
        for row in db.execute(
            """SELECT id,created,title,branch,seq FROM versions
                                                  WHERE asset=? ORDER BY seq DESC""",
            (aid,),
        )
    ]
    inputs = origins(db, vid)
    for src in inputs:
        if src["mode"] != "raw" and src["name"].lower().endswith(".zip"):
            raw = db.execute("SELECT payload FROM blobs WHERE hash=?", (src["sha"],)).fetchone()[0]
            src["entries"] = zip_notes(raw)
    # 不将系统/工具输入或隐藏上下文发送到浏览页，原始文件可由本人单独下载。
    nodes = [
        {"id": m["id"], "parent": m["parent"], "role": m["role"], "text": m["text"]}
        for m in doc["nodes"]
        if m["role"] in {"assistant", "user"} or doc["kind"] != "chat"
    ]
    current = {m["id"] for m in messages} if info["head"] == vid else set()
    notes = (
        records(db, aid, info["head"], current)
        if vid == info["head"]
        else [r for r in records(db, aid, vid, set()) if r["version"] == vid]
    )
    for rec in notes:
        if vid != info["head"]:
            rec["effective"] = False
    parents = {m["parent"] for m in doc["nodes"]}
    choices = [m["id"] for m in nodes if m["id"] not in parents]
    cited = None
    if doc["cite"]:
        ref, _, mid = doc["cite"].partition("#")
        proof = db.execute(
            "SELECT v.data FROM versions v JOIN assets a ON a.id=v.asset "
            "WHERE v.id=? AND NOT a.archived",
            (ref,),
        ).fetchone()
        if proof:
            text = json.loads(proof[0])
            message = next((m for m in text["nodes"] if m["id"] == mid and m["text"]), None)
            if message:
                cited = {"title": text["title"], "ref": doc["cite"], "text": message["text"]}
    return {
        "rev": latest(db),
        "item": info,
        "versions": versions,
        "inputs": inputs,
        "version": vid,
        "original_title": doc["title"],
        "warnings": doc["warnings"],
        "messages": messages,
        "branches": choices,
        "choice": choice,
        "path": active,
        "others": [m for m in nodes if m["id"] not in active],
        "records": notes,
        "cited": cited,
    }


def raw_file(db, batch, member=None):
    row = db.execute(
        """SELECT b.name,b.sha,bl.payload,b.mode FROM batches b JOIN blobs bl
                      ON bl.hash=b.sha WHERE b.id=?""",
        (batch,),
    ).fetchone()
    ensure(row, "原件不存在", 404)
    data, name = row["payload"], row["name"]
    ensure(digest(data) == row["sha"], "原件校验失败，已停止下载")
    if member is not None:
        ensure(row["mode"] != "raw" and name.lower().endswith(".zip"), "不是已解析的压缩包")
        with ZipFile(BytesIO(data)) as z:
            members = zip_entries(z)
            ensure(
                0 <= member < len(members) and members[member].file_size <= MAX_FILE, "请下载原包查看"
            )
            name = PurePosixPath(members[member].filename).name
            data = z.read(members[member])
    return name, data


def edit(db, aid, change):
    ensure(type(change.get("stamp")) is int, "缺少编辑时的版本号")
    row = lookup(db, aid, change["stamp"])
    op = change.get("op")
    if op == "priority":
        tags = [tag for tag in json.loads(row["tags"]) if tag != PRIORITY]
        ensure(type(change.get("value")) is bool and not row["archived"], "无效的接续设置")
        if change["value"]:
            ensure(len(tags) < 12, "请先移除一个标签，再设为优先接续")
            tags.append(PRIORITY)
        db.execute("UPDATE assets SET tags=? WHERE id=?", (stringify(tags), aid))
    elif op == "organize":
        alias = label(change.get("alias", ""), 120, required=False)
        project = label(change.get("project", ""), 50, required=False)
        tags = change.get("tags", [])
        ensure(isinstance(tags, list) and len(tags) <= 12, "标签至多 12 个")
        tags = list(dict.fromkeys(label(t, 24) for t in tags))
        db.execute(
            "UPDATE assets SET alias=?,project=?,tags=? WHERE id=?",
            (alias, project, stringify(tags), aid),
        )
    elif op in ("favorite", "archived"):
        ensure(type(change.get("value")) is bool, "缺少操作值")
        db.execute(f"UPDATE assets SET {op}=? WHERE id=?", (int(change["value"]), aid))
        if op == "archived" and change["value"]:
            # 恢复入库不会把历史授权一起恢复。
            db.execute("DELETE FROM scopes WHERE asset=?", (aid,))
    elif op == "select":
        vid = change.get("version")
        doc, choice = revision(db, aid, vid)
        if "branch" in change:
            choice = change["branch"]
            ensure(
                doc["kind"] == "chat" and isinstance(choice, str) and choice and projected(doc, choice),
                "此分支没有可读正文",
            )
            # 同一版本里改选分支也可能暴露别的内容，固定版本的客户端必须重新获得许可。
            db.execute(
                """DELETE FROM scopes WHERE asset=? AND pinned=? AND
                       client IN (SELECT id FROM grants WHERE follow=0)""",
                (aid, vid),
            )
            db.execute("UPDATE versions SET branch=? WHERE id=?", (choice, vid))
        ensure(not row["archived"], "请先从回收站还原资料")
        db.execute("UPDATE assets SET head=? WHERE id=?", (vid, aid))
    else:
        ensure(False, "未知操作")
    if op in ("organize", "select", "priority"):
        reindex(db, aid)
    return update(db, aid, op)
