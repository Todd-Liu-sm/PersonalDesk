"""一个资料库一个 SQLite 文件。仅本机服务写库，事务同时提交版本和变更序号。"""

import re
import secrets
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from time import time
from uuid import uuid4

from prototype.readers import digest, encode

DEFAULT = "0" * 32
SCHEMA = """
PRAGMA user_version=2;
CREATE TABLE library(name TEXT NOT NULL, created INTEGER NOT NULL, demo INTEGER NOT NULL);
CREATE TABLE blobs(hash TEXT PRIMARY KEY, payload BLOB NOT NULL);
CREATE TABLE batches(id TEXT PRIMARY KEY, name TEXT NOT NULL, source TEXT NOT NULL, mode TEXT NOT NULL,
    sha TEXT NOT NULL REFERENCES blobs, created INTEGER NOT NULL, cite TEXT NOT NULL DEFAULT '');
CREATE TABLE assets(id TEXT PRIMARY KEY, head TEXT NOT NULL, alias TEXT NOT NULL DEFAULT '',
    project TEXT NOT NULL, tags TEXT NOT NULL DEFAULT '[]', favorite INTEGER NOT NULL DEFAULT 0,
    archived INTEGER NOT NULL DEFAULT 0, stamp INTEGER NOT NULL DEFAULT 1, created INTEGER NOT NULL,
    updated INTEGER NOT NULL);
CREATE TABLE versions(seq INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL, asset TEXT NOT NULL REFERENCES assets,
    platform TEXT NOT NULL, external TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL,
    data TEXT NOT NULL, branch TEXT, created INTEGER NOT NULL);
CREATE INDEX revisions ON versions(asset,seq);
CREATE TABLE origins(version TEXT REFERENCES versions(id), batch TEXT REFERENCES batches,
    PRIMARY KEY(version,batch));
CREATE INDEX by_batch ON origins(batch);
CREATE TABLE records(seq INTEGER PRIMARY KEY,id TEXT UNIQUE NOT NULL,asset TEXT NOT NULL REFERENCES assets,
    version TEXT NOT NULL REFERENCES versions(id), node TEXT NOT NULL, kind TEXT NOT NULL, body TEXT NOT NULL,
    author TEXT NOT NULL, state TEXT NOT NULL, replaces TEXT UNIQUE REFERENCES records(id),
    created INTEGER NOT NULL);
CREATE INDEX by_asset ON records(asset,seq);
CREATE TABLE events(seq INTEGER PRIMARY KEY AUTOINCREMENT, at INTEGER NOT NULL, op TEXT NOT NULL, asset TEXT);
CREATE INDEX by_change ON events(asset,seq);
CREATE TABLE grants(id TEXT PRIMARY KEY, token_hash TEXT NOT NULL UNIQUE, label TEXT NOT NULL, annotate INTEGER NOT NULL,
    follow INTEGER NOT NULL, created INTEGER NOT NULL, revoked INTEGER);
CREATE TABLE scopes(client TEXT NOT NULL REFERENCES grants, asset TEXT NOT NULL REFERENCES assets,
    pinned TEXT NOT NULL REFERENCES versions(id), PRIMARY KEY(client,asset));
CREATE TABLE submissions(client TEXT REFERENCES grants, request_id TEXT, fingerprint TEXT NOT NULL, result TEXT NOT NULL,
    PRIMARY KEY(client,request_id));
CREATE TABLE inbox(enabled INTEGER NOT NULL);
INSERT INTO inbox VALUES(0);
CREATE TABLE receipts(name TEXT PRIMARY KEY, signature TEXT NOT NULL, at INTEGER NOT NULL,
    state TEXT NOT NULL, reason TEXT NOT NULL);
CREATE TABLE searchable(asset TEXT PRIMARY KEY, title TEXT, summary TEXT, body TEXT, ready INTEGER, n INTEGER,
    needs_check INTEGER, source TEXT, filename TEXT, reason TEXT);
CREATE VIRTUAL TABLE fulltext USING fts5(terms, content='', contentless_delete=1, tokenize='trigram case_sensitive 1');
"""


class Problem(ValueError):
    def __init__(self, detail, status=400):
        self.status = status
        super().__init__(detail)


def ensure(ok, detail, status=400):
    if not ok:
        raise Problem(detail, status)


def label(value, limit=80, *, required=True):
    ensure(isinstance(value, str), "需要文字")
    value = value.strip()
    ensure(
        (value or not required) and len(value) <= limit and all(ord(c) >= 32 for c in value),
        f"请填写有效名称，最多 {limit} 个字",
    )
    return value


def now():
    return int(time() * 1000)


def identity(*values):
    return digest(encode(values))


def stringify(data):
    return encode(data).decode("utf-8")


def latest(db):
    return db.execute("SELECT coalesce(max(seq),0) FROM events").fetchone()[0]


def event(db, op, asset=None):
    return db.execute("INSERT INTO events(at,op,asset) VALUES(?,?,?)", (now(), op, asset)).lastrowid


def update(db, asset, op, at=None):
    db.execute("UPDATE assets SET stamp=stamp+1, updated=? WHERE id=?", (at or now(), asset))
    return event(db, op, asset)


def lookup(db, key, stamp=None):
    row = db.execute("SELECT * FROM assets WHERE id=?", (key,)).fetchone()
    ensure(row, "资料不存在", 404)
    ensure(
        stamp is None or type(stamp) is int and row["stamp"] == stamp,
        "另一端已更新这份资料，请核对最新版本再提交。",
        409,
    )
    return row


def connect(path, new=False):
    mode = "rwc" if new else "rw"
    db = sqlite3.connect(
        path.resolve().as_uri() + "?mode=" + mode, uri=True, timeout=12, isolation_level=None
    )
    db.row_factory = sqlite3.Row
    db.create_function("fold", 1, str.lower, deterministic=True)
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("PRAGMA temp_store=MEMORY")
    return db


class Libraries:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.bases = self.root / "libraries"
        self.bases.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not self.path(DEFAULT).exists():
            self.create("我的资料库", key=DEFAULT)

    def path(self, key):
        ensure(isinstance(key, str) and re.fullmatch("[0-9a-f]{32}", key), "无效资料库", 404)
        return self.bases / (key + ".sqlite3")

    @contextmanager
    def open(self, key, *, write=False):
        path = self.path(key)
        ensure(path.is_file(), "找不到这个资料库", 404)
        db = connect(path)
        try:
            ensure(db.execute("PRAGMA user_version").fetchone()[0] == 2, "暂不支持此库版本")
            if not write:
                db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            if write and db.total_changes:
                from .transfer import check_size

                check_size(db)
            db.commit()
        finally:
            db.close()

    @contextmanager
    def staging(self, name, *, demo=False, key=None):
        """在同一目录建临时库，完成整体验证后才加入库列表。"""
        key = key or uuid4().hex
        target = self.path(key)
        tmp = self.bases / (secrets.token_hex(16) + ".tmp")
        ensure(not target.exists(), "不会覆盖已有资料库", 409)
        tmp.touch(mode=0o600, exist_ok=False)
        try:
            db = connect(tmp, True)
            try:
                db.executescript("BEGIN IMMEDIATE;\n" + SCHEMA)
                db.execute("INSERT INTO library VALUES(?,?,?)", (label(name, 48), now(), int(demo)))
                yield key, db
                from .transfer import check_size

                check_size(db)
                ensure(not db.execute("PRAGMA foreign_key_check").fetchone(), "有未还原的资料引用")
                db.commit()
                ensure(db.execute("PRAGMA quick_check").fetchone()[0] == "ok", "新库完整性检查失败")
            finally:
                db.close()
            # 通过独占创建硬链接发布，避免覆盖并发创建的目标。
            try:
                target.hardlink_to(tmp)
            except FileExistsError:
                raise Problem("目标库已存在，未覆盖", 409) from None
            except OSError:
                ensure(not target.exists(), "目标库已存在，未覆盖", 409)
                tmp.rename(target)
        finally:
            tmp.unlink(missing_ok=True)

    def create(self, name, **kw):
        with self.staging(name, **kw) as (key, db):
            event(db, "create")
        return key

    def list(self):
        result = []
        for f in self.bases.glob("*.sqlite3"):
            if re.fullmatch("[0-9a-f]{32}", f.stem):
                try:
                    with self.open(f.stem) as db:
                        row = dict(db.execute("SELECT * FROM library").fetchone())
                        result.append(dict(id=f.stem, **row, rev=latest(db)))
                except sqlite3.Error, Problem, TypeError:
                    result.append(
                        {"id": f.stem, "name": "无法打开 · " + f.stem[:6], "broken": True, "created": 0}
                    )
        return sorted(result, key=lambda row: row["created"])
