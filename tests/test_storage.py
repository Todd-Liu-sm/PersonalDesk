"""隔离临时库，只使用虚构数据。"""

from io import BytesIO
from zipfile import ZipFile

import pytest
from cabinet import access, assets, core, intake, notes, transfer
from prototype.readers import encode
from tests.samples import chatgpt, codex


@pytest.fixture
def libraries(tmp_path):
    return core.Libraries(tmp_path)


def ingest(db, name="chat.json", data=None, source="主账号"):
    data = encode([chatgpt()]) if data is None else data
    plan = intake.preview(db, core.DEFAULT, [(name, data)], source, "独立开发")
    return intake.commit(db, plan)["selected"]


def grant(db, aid, follow=False, annotate=False):
    order = {
        "label": "工具",
        "items": [{"id": aid, "stamp": core.lookup(db, aid)["stamp"]}],
        "follow": follow,
        "annotate": annotate,
    }
    return access.issue(db, order)


def note(db, aid, **kw):
    data = {"stamp": core.lookup(db, aid)["stamp"], "node": "ok", "kind": "decision", "body": "多入口"}
    return notes.write(db, aid, data | kw)["id"]


def edit(db, aid, op, **kw):
    return assets.edit(db, aid, dict(stamp=core.lookup(db, aid)["stamp"], op=op, **kw))


def test_roundtrip(libraries, tmp_path):
    with libraries.open(core.DEFAULT, write=True) as db:
        aid = ingest(db)
        token = grant(db, aid, True, True)["token"]
        old = note(db, aid)
        note(db, aid, replaces=old, body="先迁移，再开发。")
        edit(db, aid, "organize", alias="测试", tags=["重要", "已核对"], project="项目")
        edit(db, aid, "favorite", value=True)
        raw = ingest(db, "资料.bin", bytes(range(256)))
        ingest(db, "日志.jsonl", b"\n".join(encode(e) for e in codex()))
        ingest(db, "空文件.dat", b"")
        changed = chatgpt()
        changed["mapping"]["q"]["message"]["content"]["parts"] = ["改版"]
        ingest(db, data=encode(changed))
        edit(db, aid, "select", version=core.lookup(db, aid)["head"], branch="old3")
        edit(db, raw, "archived", value=True)
        before = transfer.metadata(db)
        assert len(assets.detail(db, aid)["messages"]) == 4
    out = tmp_path / "备份.zip"
    transfer.export_package(libraries, core.DEFAULT, out)
    restored = transfer.restore_package(libraries, out, "新库")
    assert restored["id"] != core.DEFAULT
    with libraries.open(restored["id"]) as db:
        after = transfer.metadata(db)
        before.pop("library")
        after.pop("library")
        assert before == after
        assert not access.grants(db)
        assert not any(i["effective"] for i in assets.detail(db, aid)["records"])
        with pytest.raises(core.Problem):
            access.call(db, token, "list_assets", {})
        assert assets.listing(db, q="迁移")["total"] == 0
        assert assets.listing(db, q="画布")["total"] == 1
    with ZipFile(out) as z:
        assert all(token.encode() not in z.read(f) for f in z.namelist())


def test_invalid_batch_and_repeat(libraries):
    with libraries.open(core.DEFAULT, write=True) as db:
        err = intake.preview(db, core.DEFAULT, [("a.md", b"ok"), ("invalid.json", b"{")], "a")
        with pytest.raises(core.Problem):
            intake.commit(db, err)
        assert not assets.listing(db)["total"]
        aid = ingest(db)
        assert not intake.preview(
            db, core.DEFAULT, [("chat.json", encode([chatgpt()]))], "主账号"
        ).preview["valid"]
        ingest(db, "another.json")
        assert len(assets.detail(db, aid)["inputs"]) == 2
        other = ingest(db, source="另一个账号")
        assert aid != other
        assert transfer.counts(db)["blobs"] == 1
        candidate = intake.preview(db, core.DEFAULT, [("new.txt", b"ok")], "主账号")
        edit(db, aid, "favorite", value=True)
        with pytest.raises(core.Problem, match="预览后"):
            intake.commit(db, candidate)


@pytest.mark.parametrize("what", ["changed", "extra", "missing", "path"])
def test_reject_modified(libraries, tmp_path, what):
    with libraries.open(core.DEFAULT, write=True) as db:
        ingest(db)
    out = tmp_path / "p.zip"
    transfer.export_package(libraries, core.DEFAULT, out)
    bad = BytesIO()
    with ZipFile(out) as inp, ZipFile(bad, "w") as dst:
        for item in inp.namelist():
            is_orig = item.startswith("data/originals/")
            if what == "missing" and is_orig:
                continue
            dst.writestr(item, inp.read(item) + (b"x" if what == "changed" and is_orig else b""))
        if what in ("extra", "path"):
            dst.writestr("unknown" if what == "extra" else "../other", b"mistake")
    with pytest.raises(ValueError):
        transfer.restore_package(libraries, bad, "不应成功")
    assert len(libraries.list()) == 1


def test_shared_access(libraries):
    with libraries.open(core.DEFAULT, write=True) as db:
        aid = ingest(db)
        private = ingest(db, "SECRET.txt", b"private")
        client = grant(db, aid, True, True)
        token = client["token"]
        fixed = grant(db, aid)["token"]

        def call(op, **kw):
            return access.call(db, token, op, {"asset": aid} | kw)

        assert "画布" not in str(call("get_asset"))
        assert "SECRET" not in str(call("list_assets"))
        with pytest.raises(core.Problem):
            call("get_asset", asset=private)
        orig = call("get_asset")
        req = {
            "asset": aid,
            "stamp": orig["stamp"],
            "node": "q",
            "body": "仅提议",
            "request_id": "same",
        }
        result = call("propose_note", **req)
        assert call("propose_note", **req)["duplicate"]
        with pytest.raises(core.Problem):
            call("propose_note", **(req | {"body": "变更"}))
        assert not call("get_asset")["records"]
        assert assets.overview(db)["counts"]["review"] == 1
        notes.resolve(
            db, aid, {"id": result["id"], "stamp": call("get_asset")["stamp"], "op": "accept"}
        )
        assert call("get_asset")["records"][0]["kind"] == "suggestion"
        old = note(db, aid)
        note(db, aid, replaces=old, body="更正后的决定")
        assert call("get_records")["records"][0]["body"] == "更正后的决定"
        changed = chatgpt()
        changed.pop("current_node")
        ingest(db, data=encode(changed))
        with pytest.raises(core.Problem):
            call("get_asset")
        assert call("list_assets")["items"][0]["status"] == "needs_review"
        assert access.call(db, fixed, "list_assets", {})["items"][0]["status"] == "version_changed"
        edit(db, aid, "select", version=core.lookup(db, aid)["head"], branch="old3")
        assert not call("get_asset")["records"]
        assert "画布" in str(call("get_asset"))
        access.revoke(db, client["id"])
        with pytest.raises(core.Problem):
            call("list_assets")
