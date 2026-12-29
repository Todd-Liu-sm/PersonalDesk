"""开放迁移包。使用 BagIt 验证，SQLite 一致性副本用于导出，恢复重放数据而不打开外来数据库。"""

import json
import re
import shutil
import sqlite3
import tempfile
import threading
from contextlib import closing
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile

import bagit
from prototype import vault
from prototype.readers import digest, encode

from . import assets, notes
from .core import Problem, connect, ensure, event, label
from .formats import MIB, branch, filename, zip_entries
from .intake import commit, preview

FORMAT = "cangye/1"
LIMIT = 8192 * MIB
MAX_METADATA = 192 * MIB
MAX_ORIGINALS = 100000
META = {"bagit.txt", "bag-info.txt", "manifest-sha256.txt", "tagmanifest-sha256.txt"}
REQUIRED = META | {"data/catalog.json", "data/views.jsonl"}
GUARD = threading.Lock()
TABLES = {
    "batches": "id,name,source,mode,sha,created,cite",
    "assets": "id,head,alias,project,tags,favorite,archived,stamp,created,updated",
    "versions": "id,asset,platform,external,kind,title,branch,created",
    "origins": "version,batch",
    "records": "id,asset,version,node,kind,body,author,state,replaces,created",
}


def check_size(db):
    """写入前留够 ZIP 和 BagIt 校验清单的开销，不能导出的批次不提交。

    octet_length 对列取字节数，无需把每个原件加载进 Python。
    """
    originals, size = db.execute(
        "SELECT count(*), coalesce(sum(octet_length(payload)),0) FROM blobs"
    ).fetchone()
    ensure(originals <= MAX_ORIGINALS, "原件数超过单库迁移上限，请另建资料库。")
    pages = db.execute("PRAGMA page_count").fetchone()[0]
    page_size = db.execute("PRAGMA page_size").fetchone()[0]
    if pages * page_size < min(MAX_METADATA // 10, LIMIT // 10):
        return
    views = db.execute("SELECT coalesce(sum(octet_length(data)+1),0) FROM versions").fetchone()[0]
    index = 4096
    for table_name, fields in TABLES.items():
        args = ",".join(f"'{k}',{k}" for k in fields.split(","))
        index += db.execute(
            f"SELECT coalesce(sum(octet_length(json_object({args}))+1),0) FROM {table_name}"
        ).fetchone()[0]
    ensure(
        index <= MAX_METADATA and size + views + index + originals * 512 + 65536 < LIMIT,
        "导入后无法生成完整迁移包，本次改动已取消。请另建资料库。",
    )


def counts(db):
    return {t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in (*TABLES, "blobs")}


def table(db, t):
    return [dict(row) for row in db.execute(f"SELECT {TABLES[t]} FROM {t} ORDER BY rowid")]


def snapshot(libraries, key, tmp):
    with closing(connect(libraries.path(key))) as src, closing(sqlite3.connect(tmp)) as dest:
        src.backup(dest, pages=512)


def metadata(db):
    library = dict(db.execute("SELECT * FROM library").fetchone())
    return {
        "format": FORMAT,
        "library": library,
        "counts": counts(db),
        **{t: table(db, t) for t in TABLES},
    }


def write_payload(db, folder):
    originals = folder / "originals"
    originals.mkdir(parents=True)
    document = metadata(db)
    index = encode(document)
    ensure(
        len(index) <= MAX_METADATA and document["counts"]["blobs"] <= MAX_ORIGINALS,
        "资料库超过本版单个迁移包的容量，请保留源库。",
    )
    (folder / "catalog.json").write_bytes(index)
    with (folder / "views.jsonl").open("xb") as fp:
        for row in db.execute("SELECT data FROM versions ORDER BY seq"):
            fp.write(row[0].encode() + b"\n")
    for row in db.execute("SELECT hash,payload FROM blobs"):
        ensure(digest(row[1]) == row[0], "库中原件校验失败，停止导出。")
        (originals / row[0]).write_bytes(row[1])
    return document["counts"]


def export_package(libraries, key, target):
    """工作目录与交付文件均由调用方在私有临时目录新建。"""
    target = Path(target).resolve()
    with tempfile.TemporaryDirectory(prefix="cy-export-") as td:
        folder = Path(td) / "bundle"
        snapshot(libraries, key, Path(td) / "snapshot.db")
        with closing(connect(Path(td) / "snapshot.db")) as db:
            summary = write_payload(db, folder)
        # 该版本的 make_bag 内部短时改变进程当前目录。所有应用路径均为绝对路径。
        with GUARD:
            bag = bagit.make_bag(str(folder), checksums=["sha256"], processes=1)
            ensure(bag.validate(), "生成的迁移包未通过校验。")
        with ZipFile(target, "x", compression=ZIP_STORED, allowZip64=True) as out:
            for file in sorted(folder.rglob("*")):
                if file.is_file():
                    out.write(file, file.relative_to(folder).as_posix())
        ensure(target.stat().st_size <= LIMIT, "超过 8 GiB 单包上限，请保留源库。")
        with ZipFile(target) as final:
            ensure(not final.testzip(), "写入迁移包后校验失败。")
        return summary


def unpack(source, directory):
    # 只按固定白名单复制流。永远不解开用户原件中嵌套的 ZIP 路径。
    with ZipFile(source) as z:
        entries = zip_entries(z, LIMIT, MAX_ORIGINALS + len(REQUIRED))
        names = {i.filename for i in entries}
        ensure(REQUIRED <= names, "请选择藏页导出的完整 ZIP 迁移包。")
        ensure(len(z.infolist()) == len(names), "含未登记的目录记录")
        for entry in entries:
            name = entry.filename
            ensure(
                name in REQUIRED or re.fullmatch("data/originals/[a-f0-9]{64}", name),
                "包内存在未登记文件",
            )
            if name in META:
                ensure(entry.file_size < 16 * MIB, "校验清单异常")
            if name == "data/catalog.json":
                ensure(entry.file_size <= MAX_METADATA, "清单超过限额")
            if name.startswith("data/originals/"):
                ensure(entry.file_size <= 128 * MIB, "原件超过限额")
            path = directory / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with z.open(entry) as src, path.open("xb") as dest:
                shutil.copyfileobj(src, dest)
            ensure(path.stat().st_size == entry.file_size, "解压大小不符")
    for manifest, expected in (
        ("manifest-sha256.txt", names - META),
        ("tagmanifest-sha256.txt", META - {"tagmanifest-sha256.txt"}),
    ):
        files = []
        for line in (directory / manifest).read_text(encoding="utf-8").splitlines():
            match = re.fullmatch(r"[0-9a-f]{64} +([^ ]+)", line)
            ensure(match and match[1] in expected, "校验清单引用了未知路径")
            files.append(match[1])
        ensure(set(files) == expected and len(files) == len(expected), "校验清单有重复或缺项")
    ensure(
        (directory / "bagit.txt").read_text(encoding="utf-8").splitlines()
        == ["BagIt-Version: 0.97", "Tag-File-Character-Encoding: UTF-8"],
        "不支持该迁移包版本",
    )
    try:
        bagit.Bag(str(directory)).validate(processes=1)
    except bagit.BagError:
        raise Problem("原件或清单校验失败，请检查副本是否损坏。") from None
    doc = json.loads((directory / "data/catalog.json").read_bytes())
    ensure(isinstance(doc, dict) and doc.get("format") == FORMAT, "迁移包版本不受支持")
    ensure(set(doc) == {"format", "library", "counts", *TABLES}, "有未知字段，停止恢复以避免丢失")
    for t, fields in TABLES.items():
        ensure(
            isinstance(doc[t], list)
            and all(isinstance(r, dict) and set(r) == set(fields.split(",")) for r in doc[t]),
            "表字段与版本不符",
        )
    expected_names = REQUIRED | {"data/originals/" + row["sha"] for row in doc["batches"]}
    ensure(names == expected_names, "原件集合与导入批次不一致")
    return doc


def natural(n):
    return type(n) is int and 0 <= n < 2**53


def rebuild(db, descriptor, payload):
    for batch in descriptor["batches"]:
        filename(batch["name"])
        source = (payload / "originals" / batch["sha"]).read_bytes()
        ensure(digest(source) == batch["sha"] and natural(batch["created"]), "原件或导入时间异常")
        plan = preview(
            db,
            "restore",
            [(batch["name"], source)],
            batch["source"],
            mode=batch["mode"],
            cite=batch["cite"],
        )
        ensure(plan.preview["valid"], "原件无法被当前版本重新解析")
        commit(db, plan, batch["created"])
    with (payload / "views.jsonl").open("rb") as views:
        for row in db.execute("SELECT data FROM versions ORDER BY seq"):
            data = row[0].encode() + b"\n"
            ensure(views.read(len(data)) == data, "正文或分支与原件不一致，请保留旧库")
        ensure(not views.read(1), "包中有无法还原的正文")
    for version in descriptor["versions"]:
        selected = version["branch"]
        if selected is not None:
            doc, _ = assets.revision(db, version["asset"], version["id"])
            ensure(isinstance(selected, str) and selected and branch(doc, selected), "未能恢复手动分支")
            db.execute("UPDATE versions SET branch=? WHERE id=?", (selected, version["id"]))
    for item in descriptor["assets"]:
        assets.revision(db, item["id"], item["head"])
        label(item["alias"], 120, required=False)
        label(item["project"], 50, required=False)
        tags = json.loads(item["tags"])
        ensure(
            isinstance(tags, list) and len(tags) <= 12 and all(label(t, 24) for t in tags), "无效标签"
        )
        ensure(
            item["archived"] in (0, 1)
            and item["favorite"] in (0, 1)
            and all(natural(item[k]) for k in ("created", "updated", "stamp")),
            "资料状态不受支持",
        )
        db.execute(
            """UPDATE assets SET head=:head,alias=:alias,project=:project,tags=:tags,favorite=:favorite,
                      archived=:archived,stamp=:stamp,created=:created,updated=:updated WHERE id=:id""",
            item,
        )
    seen = {}
    for record in descriptor["records"]:
        doc, _ = assets.revision(db, record["asset"], record["version"])
        ensure(
            record["kind"] in notes.TYPES
            and record["state"] in notes.STATES
            and natural(record["created"])
            and re.fullmatch("[0-9a-f]{32}", record["id"]),
            "有不支持的记忆记录",
        )
        ensure(
            not record["node"] or any(m["id"] == record["node"] for m in doc["nodes"]),
            "记录引用的原文不存在",
        )
        ensure(record["kind"] == "note" or record["node"], "决定缺少依据")
        notes.body_text(record["body"])
        label(record["author"], 64)
        if record["kind"] == "suggestion":
            ensure(record["author"].startswith("智能体 · "), "提议归属错误")
        else:
            ensure(
                record["author"] == "本人" and record["state"] not in ("pending", "dismissed"),
                "非提议的归属或状态错误",
            )
        if record["replaces"]:
            old = seen.get(record["replaces"])
            ensure(
                old
                and old["asset"] == record["asset"]
                and old["kind"] == record["kind"]
                and old["state"] == "replaced",
                "取代链不完整",
            )
        seen[record["id"]] = record
        db.execute(
            """INSERT INTO records(id,asset,version,node,kind,body,author,state,replaces,created)
                      VALUES(:id,:asset,:version,:node,:kind,:body,:author,:state,:replaces,:created)""",
            record,
        )
    ensure(
        {r["id"] for r in seen.values() if r["state"] == "replaced"}
        == {r["replaces"] for r in seen.values() if r["replaces"]},
        "有悬空的更正记录",
    )
    for item in descriptor["assets"]:
        assets.reindex(db, item["id"])
    for t in TABLES:
        ensure(table(db, t) == descriptor[t], "还原后内容与原包不一致，未发布新库。")
    ensure(counts(db) == descriptor["counts"], "恢复前后的统计不一致")
    event(db, "restore")
    return descriptor["counts"]


def legacy(libraries, source, name, folder):
    """旧快照由原版还原器校验。错误或缺失的历史引用不静默略过。"""
    old = folder / "prior.db"
    vault.restore(old, source)
    with vault.database(old) as prior, libraries.staging(name) as (key, db):
        for (raw,) in prior.execute("SELECT metadata FROM imports ORDER BY seq"):
            meta = json.loads(raw)
            payload = prior.execute(
                "SELECT payload FROM blobs WHERE hash=?", (meta["sha256"],)
            ).fetchone()[0]
            plan = preview(
                db, key, [(meta["name"], payload)], meta["source"], mode=meta["kind"], cite=meta["cite"]
            )
            commit(db, plan)
        before = [r[0] for r in prior.execute("SELECT id FROM revisions ORDER BY seq")]
        after = [r[0] for r in db.execute("SELECT id FROM versions ORDER BY seq")]
        ensure(before == after, "升级后旧版本标识不一致，未发布新库。")
        for sha, payload in prior.execute("SELECT hash,payload FROM blobs"):
            matched = db.execute("SELECT payload FROM blobs WHERE hash=?", (sha,)).fetchone()
            ensure(matched and matched[0] == payload, "升级后原件不一致")
        event(db, "upgrade")
        result = counts(db)
    return {"id": key, "counts": result, "verified": True, "grants": 0, "legacy": True}


def restore_package(libraries, source, name):
    with tempfile.TemporaryDirectory(prefix="cy-restore-") as td:
        folder = Path(td)
        with ZipFile(source) as wrapper:
            entries = set(wrapper.namelist())
        if {"manifest.json", "manifest.sha256"} <= entries:
            return legacy(libraries, source, name, folder)
        document = unpack(source, folder)
        with libraries.staging(name, demo=bool(document["library"]["demo"])) as (key, db):
            result = rebuild(db, document, folder / "data")
        return {"id": key, "counts": result, "verified": True, "grants": 0}
