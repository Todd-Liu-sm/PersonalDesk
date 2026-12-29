"""事务、授权和容量边界回归。"""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from cabinet import access, assets, core, intake, transfer

from .test_storage import edit, grant, ingest


def test_mutation_race_and_visibility(tmp_path):
    libs = core.Libraries(tmp_path)
    with libs.open(core.DEFAULT, write=True) as db:
        asset = ingest(db)
        before = core.latest(db)
        stamp = core.lookup(db, asset)["stamp"]
        token = grant(db, asset, False)["token"]

    def change(name):
        try:
            with libs.open(core.DEFAULT, write=True) as writer:
                assets.edit(writer, asset, {"op": "organize", "stamp": stamp, "alias": name})
            return "ok"
        except core.Problem as exc:
            return exc.status

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(change, ["相同版本甲", "相同版本乙"]))
    assert results.count("ok") == 1 and results.count(409) == 1
    with libs.open(core.DEFAULT, write=True) as db:
        edit(db, asset, "select", version=core.lookup(db, asset)["head"], branch="old3")
        assert access.call(db, token, "list_assets", {})["items"] == []
        token = grant(db, asset, True)["token"]
        edit(db, asset, "archived", value=True)
        edit(db, asset, "archived", value=False)
        assert access.call(db, token, "list_assets", {})["items"] == []
        assert core.latest(db) > before


def test_abort_after_batch_and_size_guard(tmp_path, monkeypatch):
    libs = core.Libraries(tmp_path)
    with libs.open(core.DEFAULT, write=True) as writer:
        ingest(writer)
        with libs.open(core.DEFAULT) as snapshot:
            assert assets.overview(snapshot)["counts"]["total"] == 0
    with libs.open(core.DEFAULT) as reader:
        before = core.latest(reader)
        assert assets.overview(reader)["counts"]["total"] == 1
    apply = transfer.LIMIT
    monkeypatch.setattr(transfer, "LIMIT", 128 * 1024)
    with pytest.raises(core.Problem, match="迁移包"), libs.open(core.DEFAULT, write=True) as failed:
        ingest(failed, "large.dat", b"x" * 100000)
    monkeypatch.setattr(transfer, "LIMIT", apply)
    with libs.open(core.DEFAULT) as db:
        assert core.latest(db) == before
        assert assets.overview(db)["counts"]["total"] == 1


def test_raw_names_and_deleted_evidence(tmp_path):
    libs = core.Libraries(tmp_path)
    with libs.open(core.DEFAULT, write=True) as db:
        for name in ["../文档.md", "sub\\文档.md", "D:/file.md", "..", "文档.md:stream", "a\0b"]:
            assert not intake.preview(db, core.DEFAULT, [(name, b"body")], "demo").preview["valid"]
        asset = ingest(db)
        before = core.lookup(db, asset)
        key = grant(db, asset, False, False)["token"]
        with pytest.raises(core.Problem):
            access.call(
                db,
                key,
                "propose_note",
                {
                    "asset": asset,
                    "node": "ok",
                    "body": "无权",
                    "request_id": "demo",
                    "stamp": before["stamp"],
                },
            )
        with pytest.raises(core.Problem):
            access.call(db, key, "get_evidence", {"asset": asset, "ref": before["head"] + "#old"})
        assert assets.listing(db, q="本机不存在")["total"] == 0


def test_document_edit_and_restore(tmp_path):
    libraries = core.Libraries(tmp_path)
    old = "旧版正文\r\n".encode("utf-8-sig")
    with libraries.open(core.DEFAULT, write=True) as db:
        aid = ingest(db, "工作.md", old)
        doc = assets.detail(db, aid)
        fixed = grant(db, aid)["token"]
        follower = grant(db, aid, True)["token"]
        request = {"stamp": doc["item"]["stamp"], "body": "新的正文"}
        intake.revise(db, core.DEFAULT, aid, request)
        assert access.call(db, fixed, "list_assets", {})["items"][0]["status"] == "version_changed"
        assert "新的正文" in str(access.call(db, follower, "get_asset", {"asset": aid}))
        with pytest.raises(core.Problem, match="另一端"):
            intake.revise(db, core.DEFAULT, aid, request)
        request["stamp"] = core.lookup(db, aid)["stamp"]
        intake.revise(db, core.DEFAULT, aid, request | {"body": "最近一版"})
        request["stamp"] = core.lookup(db, aid)["stamp"]
        with pytest.raises(core.Problem, match="已有版本"):
            intake.revise(db, core.DEFAULT, aid, request)
        chat = ingest(db)
        with pytest.raises(core.Problem, match="普通文档"):
            intake.revise(
                db, core.DEFAULT, chat, {"stamp": core.lookup(db, chat)["stamp"], "body": "修改"}
            )
    path = tmp_path / "修改与恢复.zip"
    transfer.export_package(libraries, core.DEFAULT, path)
    restored = transfer.restore_package(libraries, path, "恢复")
    with libraries.open(restored["id"]) as db:
        detail = assets.detail(db, aid)
        assert len(detail["versions"]) == 3 and detail["messages"][0]["text"] == "最近一版"
        assert detail["inputs"][0]["mode"] == "revision"
        assert assets.raw_file(db, doc["inputs"][0]["id"])[1] == old


def test_export_has_one_consistent_snapshot(tmp_path, monkeypatch):
    """在快照已经生成、打包尚未开始时提交新版本，防止一次导出拼接两次读取。"""
    libraries = core.Libraries(tmp_path)
    with libraries.open(core.DEFAULT, write=True) as db:
        aid = ingest(db, "手记.md", "快照前".encode())
    copied, resume = Event(), Event()
    snapshot = transfer.snapshot

    def pause(*args):
        snapshot(*args)
        copied.set()
        assert resume.wait(12)

    monkeypatch.setattr(transfer, "snapshot", pause)
    bundle = tmp_path / "并发.zip"
    with ThreadPoolExecutor(1) as pool:
        export = pool.submit(transfer.export_package, libraries, core.DEFAULT, bundle)
        try:
            assert copied.wait(12)
            with libraries.open(core.DEFAULT, write=True) as db:
                assert ingest(db, "手记.md", "快照后".encode()) == aid
        finally:
            resume.set()
        assert export.result()["versions"] == 1
    restored = transfer.restore_package(libraries, bundle, "时间点")
    for key, text, size in ((core.DEFAULT, "快照后", 2), (restored["id"], "快照前", 1)):
        with libraries.open(key) as db:
            detail = assets.detail(db, aid)
            assert detail["messages"][0]["text"] == text
            assert len(detail["versions"]) == size
            assert assets.raw_file(db, detail["inputs"][0]["id"])[1] == text.encode()
