from io import BytesIO
from zipfile import ZipFile

from cabinet import access, assets, core, intake, transfer
from cabinet.sample import deepseek, dsh, gpt
from prototype import vault
from prototype.readers import encode


def test_upgrade_with_reference(tmp_path):
    lib = core.Libraries(tmp_path)
    with vault.database(tmp_path / "old.db", True) as prior:
        vault.ingest(prior, "资料.json", encode(deepseek(False)), "主账号")
        original = vault.ingest(prior, "资料.json", encode(deepseek()), "主账号")["new"][0]
        ref = original + "#3"
        memo = vault.ingest(prior, "观察.md", b"demo", "partner", "reflection", ref)["new"][0]
        vault.ingest(prior, "session.zip", dsh(), "工作")
        vault.ingest(prior, "资料.json", encode(deepseek()), "另一个账号")
        old = vault.exchange(prior)
        before = [v["id"] for v in vault.catalog(prior)]
    upgrade = transfer.restore_package(lib, BytesIO(old), "旧库升级")
    assert upgrade["legacy"] and upgrade["counts"]["versions"] == len(before)
    path = tmp_path / "new.zip"
    transfer.export_package(lib, upgrade["id"], path)
    fresh = transfer.restore_package(lib, path, "再搬一次")
    for result in (upgrade, fresh):
        with lib.open(result["id"], write=True) as db:
            after = [r[0] for r in db.execute("SELECT id FROM versions ORDER BY seq DESC")]
            assert after == before
            memo_id = db.execute("SELECT asset FROM versions WHERE id=?", (memo,)).fetchone()[0]
            detail = assets.detail(db, memo_id)
            assert detail["cited"]["ref"] == ref
            assert "工作时直接" in detail["cited"]["text"]
            grant = access.issue(
                db, {"label": "只读观察", "items": [{"id": memo_id, "stamp": detail["item"]["stamp"]}]}
            )
            assert "工作时直接" not in str(
                access.call(db, grant["token"], "get_asset", {"asset": memo_id})
            )


def test_zip_and_hidden(tmp_path):
    lib = core.Libraries(tmp_path)
    with lib.open(core.DEFAULT, write=True) as db:
        stream = BytesIO()
        with ZipFile(stream, "w") as z:
            for i in range(2):
                doc = gpt(str(i), "导入练习", "中英混合用户提问", "不应泄漏")
                doc["mapping"]["a"]["message"]["metadata"] = {
                    "is_visually_hidden_from_conversation": True
                }
                z.writestr(f"conversations-{i:03d}.json", encode([doc]))
            z.writestr("att/test.bin", bytes([0, 1, 3, 255]))
        plan = intake.preview(db, core.DEFAULT, [("chat.zip", stream.getvalue())], "导入账号")
        aid = intake.commit(db, plan)["selected"]
        for q in ("中", "英混", "用户提问"):
            assert assets.listing(db, q=q)["total"] == 2
        assert assets.listing(db, q="泄漏")["total"] == 0
        detail = assets.detail(db, aid)
        assert "不应泄漏" not in str(detail)
        assert assets.raw_file(db, detail["inputs"][0]["id"], 2)[1] == bytes([0, 1, 3, 255])
        assert assets.raw_file(db, detail["inputs"][0]["id"])[1] == stream.getvalue()
