"""把本人决定、伙伴观察、承诺和提议按出处留档。更正不断开旧证据。"""

from uuid import uuid4

from .assets import reindex, revision
from .core import ensure, lookup, now, update
from .formats import projected

TYPES = {"decision", "observation", "promise", "note", "suggestion"}
STATES = {"pending", "active", "replaced", "withdrawn", "dismissed"}


def body_text(value):
    ensure(
        isinstance(value, str) and 0 < len(value.strip()) <= 4000 and "\x00" not in value,
        "请填写 1 至 4000 字的内容",
    )
    return value.strip()


def write(db, aid, request, agent=None):
    stamp = request.get("stamp")
    ensure(type(stamp) is int, "缺少编辑时的版本号")
    item = lookup(db, aid, stamp)
    ensure(not item["archived"], "回收站中的资料不能继续添加记录")
    vid = item["head"]
    doc, choice = revision(db, aid, vid)
    visible = {m["id"] for m in projected(doc, choice)}
    mid = request.get("node", "")
    ensure(isinstance(mid, str) and (not mid or mid in visible), "所选消息不在当前可读分支")
    ensure(not agent or mid in visible, "提议需要引用当前消息")
    kind = "suggestion" if agent else request.get("kind", "note")
    ensure(kind in TYPES and (kind != "suggestion" or agent), "不支持此记录类型")
    ensure(kind == "note" or mid in visible, "请先选择当前分支的一条原文作为依据")
    body = body_text(request.get("body"))
    author = "智能体 · " + agent if agent else "本人"
    replaces = None if agent else request.get("replaces") or None
    if replaces:
        old = db.execute("SELECT * FROM records WHERE id=? AND asset=?", (replaces, aid)).fetchone()
        ensure(
            old and old["state"] == "active" and old["kind"] == kind, "旧记录已变化或类型不一致。", 409
        )
        db.execute("UPDATE records SET state='replaced' WHERE id=?", (replaces,))
    rid = uuid4().hex
    db.execute(
        """INSERT INTO records(id,asset,version,node,kind,body,author,state,replaces,created)
                  VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (rid, aid, vid, mid, kind, body, author, "pending" if agent else "active", replaces, now()),
    )
    reindex(db, aid)
    rev = update(db, aid, "proposal" if agent else "record")
    return {"rev": rev, "id": rid}


def resolve(db, aid, request):
    ensure(type(request.get("stamp")) is int, "缺少确认时的版本号")
    item = lookup(db, aid, request["stamp"])
    ensure(not item["archived"], "请先还原资料")
    row = db.execute(
        "SELECT * FROM records WHERE asset=? AND id=?", (aid, request.get("id"))
    ).fetchone()
    ensure(row, "没有这条记录", 404)
    state = {"accept": "active", "dismiss": "dismissed", "withdraw": "withdrawn"}.get(request.get("op"))
    ensure(
        state and row["state"] == ("active" if state == "withdrawn" else "pending"), "该记录已处理", 409
    )
    if state == "active":
        ensure(
            row["version"] == item["head"]
            and row["node"] in {m["id"] for m in projected(*revision(db, aid, item["head"]))},
            "提议依据已经过期，请忽略并从最新原文重新记录。",
            409,
        )
    db.execute("UPDATE records SET state=? WHERE id=?", (state, row["id"]))
    reindex(db, aid)
    return update(db, aid, state)
