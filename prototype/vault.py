"""每个项目一个本地库。原始文件、来源批次和可读视图各自保留。"""
from contextlib import contextmanager
import io
import json
from pathlib import Path
import sqlite3
from zipfile import ZipFile

if __package__:
    from .readers import (MAX_FILE, MAX_UNPACKED, array, checked_zip, digest, encode, obj, read, require)
else:
    from readers import (MAX_FILE, MAX_UNPACKED, array, checked_zip, digest, encode, obj, read, require)

SCHEMA = """
CREATE TABLE blobs(hash TEXT PRIMARY KEY, payload BLOB NOT NULL);
CREATE TABLE imports(seq INTEGER PRIMARY KEY, key TEXT UNIQUE, metadata TEXT NOT NULL);
CREATE TABLE revisions(seq INTEGER PRIMARY KEY, id TEXT UNIQUE, asset TEXT, view TEXT NOT NULL);
CREATE TABLE origins(revision TEXT, batch TEXT, PRIMARY KEY(revision,batch));
PRAGMA user_version=1;
"""


@contextmanager
def database(path, new=False):
    path = Path(path).resolve()
    if new:
        path.touch(exist_ok=False)
    db = sqlite3.connect(path.as_uri()+"?mode=rw", uri=True)
    try:
        if new:
            db.executescript(SCHEMA)
        require(db.execute("PRAGMA user_version").fetchone()[0] == 1, "不支持此项目库版本")
        with db:
            yield db
    finally:
        db.close()


def get(db, version):
    row = db.execute("SELECT view FROM revisions WHERE id=?", (version,)).fetchone()
    require(row, "未找到该版本")
    return json.loads(row[0])


def catalog(db):
    return [json.loads(row[0]) for row in db.execute("SELECT view FROM revisions ORDER BY seq DESC")]


def ingest(db, name, data, source, kind="auto", cite=""):
    require(isinstance(name,str) and name and Path(name).name==name and "/" not in name and
            "\\" not in name and name not in (".",".."), "无效原件名")
    require(isinstance(source,str) and source.strip(), "需要来源别名")
    require(isinstance(cite, str) and isinstance(kind, str), "分类或出处格式错误")
    if cite:
        version, _, node_id = cite.partition("#")
        require(kind == "reflection" and any(m["id"]==node_id and m["role"]!="structure"
                for m in get(db,version)["nodes"]), "找不到观察所引用的消息")
    require(kind != "reflection" or cite, "伙伴观察必须引用原文")
    sha = digest(data)
    meta = dict(name=name, sha256=sha, source=source, kind=kind, cite=cite)
    batch = digest(encode(meta))
    if db.execute("SELECT 1 FROM imports WHERE key=?", (batch,)).fetchone():
        return {"name":name, "duplicate":True, "new":[]}
    records = read(name, data, kind)
    # 在写入前检查新增记录对快照限额的影响。相同原件在不同来源下只占一份。
    fresh = not db.execute("SELECT 1 FROM blobs WHERE hash=?", (sha,)).fetchone()
    count, size = db.execute("SELECT count(*),coalesce(sum(length(payload)),0) FROM blobs").fetchone()
    batches, meta_bytes = db.execute(
        "SELECT count(*),coalesce(sum(length(CAST(metadata AS BLOB))),0) FROM imports").fetchone()
    revisions = db.execute("SELECT count(*) FROM revisions").fetchone()[0]
    # 清单格式固定，版本是 64 位十六进制。按所有条目都是新版本保守估计。
    limit = 128 + meta_bytes + len(encode(meta)) + batches + 67*(revisions+len(records))
    require(batches<4096 and count+fresh<=4094 and
            size+len(data)*fresh+limit+64<=MAX_UNPACKED,"导入后将超过小样快照上限，请另建项目库")
    db.execute("INSERT OR IGNORE INTO blobs VALUES(?,?)",(sha,data))
    db.execute("INSERT INTO imports(key,metadata) VALUES(?,?)",(batch,encode(meta).decode()))
    added = []
    for entry in records:
        asset = digest(encode([source,entry["platform"],entry["kind"],entry["external"]]))
        version = digest(encode([asset,entry.pop("fingerprint"),cite]))
        entry.update(id=version, asset=asset, source=source, filename=name, cite=cite)
        cur = db.execute("INSERT OR IGNORE INTO revisions(id,asset,view) VALUES(?,?,?)",
                         (version,asset,encode(entry).decode()))
        if cur.rowcount:
            added.append(version)
        db.execute("INSERT INTO origins VALUES(?,?)",(version,batch))
    return {"name":name, "duplicate":False, "new":added}


def ingest_file(db, path, source, kind="auto", cite=""):
    file = Path(path)
    require(file.is_file() and file.stat().st_size<=MAX_FILE, "需要 32 MiB 以内的常规文件")
    return ingest(db,file.name,file.read_bytes(),source,kind,cite)


def exchange(db):
    """清单引用内容指纹，包内不用来自原文的文件名作为写入路径。"""
    manifest = {"format":"personal-archive/1",
                "imports":[json.loads(r[0]) for r in db.execute("SELECT metadata FROM imports ORDER BY seq")],
                "versions":[r[0] for r in db.execute("SELECT id FROM revisions ORDER BY seq")]}
    index = encode(manifest)
    count, size = db.execute("SELECT count(*),coalesce(sum(length(payload)),0) FROM blobs").fetchone()
    require(count<=4094 and size+len(index)+64<=MAX_UNPACKED,"快照超过原型 96 MiB 限额")
    buf = io.BytesIO()
    with ZipFile(buf,"w") as z:
        z.writestr("manifest.json",index)
        z.writestr("manifest.sha256",digest(index))
        for sha,data in db.execute("SELECT hash,payload FROM blobs ORDER BY hash"):
            require(digest(data)==sha,"原件校验失败")
            z.writestr("originals/"+sha,data)
    return buf.getvalue()


def restore(path, package):
    """先在内存里核对清单和每个原件，再写入新库。拒绝覆盖已有文件。"""
    path = Path(path)
    require(not path.exists(), "恢复目标必须是新文件")
    scratch = sqlite3.connect(":memory:")
    try:
        scratch.executescript(SCHEMA)
        with ZipFile(package) as z, scratch:
            names = checked_zip(z)
            expected = {"manifest.json","manifest.sha256"}
            require(expected<=names,"快照缺少清单或校验值")
            raw = z.read("manifest.json")
            require(z.read("manifest.sha256")==digest(raw).encode(),"快照清单校验失败")
            manifest = obj(json.loads(raw))
            require(manifest.get("format")=="personal-archive/1","快照格式不兼容")
            records = array(manifest["imports"])
            require(len(records)<=4096, "快照批次数超限")
            for item in records:
                filename = "originals/"+obj(item)["sha256"]
                expected.add(filename)
                require(filename in names,"快照原件缺失")
                payload = z.read(filename)
                require(digest(payload)==item["sha256"],"原件校验失败")
                result = ingest(scratch,item["name"],payload,item["source"],item["kind"],item["cite"])
                require(not result["duplicate"],"快照含重复批次")
            require(expected==names,"快照有未列入清单的文件")
            restored = [r[0] for r in scratch.execute("SELECT id FROM revisions ORDER BY seq")]
            require(restored==manifest["versions"],"重建版本不一致")
        path.touch(exist_ok=False)
        dest = sqlite3.connect(path)
        try:
            scratch.backup(dest)
        finally:
            dest.close()
    finally:
        scratch.close()


def projection(doc):
    """浏览页与命令行共用同一份输出白名单。"""
    require(doc["path"],"缺少可信分支标记，暂不提供给客户端")
    nodes = {m["id"]:m for m in doc["nodes"]}
    allowed = ("user","assistant") if doc["kind"]=="chat" else ("companion","document","persona","profile","memory")
    messages = [nodes[k].copy() for k in doc["path"] if nodes[k]["role"] in allowed and nodes[k]["text"]]
    require(messages,"没有可读正文")
    item = {k:doc[k] for k in ("id","title","kind","platform","warnings")}
    item["messages"] = messages
    if doc["cite"]:
        item["cite"] = doc["cite"]
    visible = {m["id"] for m in messages}
    for m in messages:
        if m["parent"] not in visible:
            m["parent"] = None
    return item


def context(db, versions):
    """显式挑选的只读副本。不提供数据库路径、原始压缩包或未选分支。"""
    require(versions and len(versions)==len(set(versions)), "请指定不重复的版本")
    items = [projection(get(db,version)) for version in versions]
    refs = {i["id"]+"#"+m["id"] for i in items for m in i["messages"]}
    for item in items:
        if item.get("cite") not in refs:
            item.pop("cite",None)
    return {"format":"selected-archive/1","items":items}
