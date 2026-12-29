from concurrent.futures import ThreadPoolExecutor

import httpx
from cabinet.core import DEFAULT

from .live_server import authorize, import_files, ok, service


def test_live(tmp_path):
    with service(tmp_path) as (app, base, _token):
        path = "/api/" + DEFAULT
        assert app.get(path + "/screen", headers={"Origin": "https://example.net"}).status_code == 403
        assert app.get(path + "/screen", headers={"Host": "example.net"}).status_code == 403
        assert app.get(path + "/screen", headers={"Authorization": "Bearer wrong"}).status_code == 401
        imported = import_files(app, DEFAULT, [("test.md", "# 旧记录\n旧内容".encode())])
        aid = imported["selected"]
        item = ok(app.get(path + "/screen"))["items"][0]
        gid, config = authorize(app, DEFAULT, item, True)
        secret = config["env"]["CANGYE_GRANT"]
        with httpx.Client(
            base_url=base, headers={"Authorization": "Bearer " + secret}, trust_env=False, timeout=15
        ) as other:

            def read(op, **params):
                return other.post(f"/v1/{DEFAULT}/{op}", json=params)

            assert other.get(path + "/screen").status_code == 401
            head = ok(read("list_assets"))
            with ThreadPoolExecutor() as pool:
                pending = pool.submit(read, "changes", cursor=head["cursor"], wait=10)
                import_files(app, DEFAULT, [("test.md", "# 本次更正\n新内容".encode())])
                updated = ok(pending.result(timeout=5))
            assert updated["changed"] and updated["cursor"] != head["cursor"]
            assert read("get_asset", asset=aid, stamp=item["stamp"]).status_code == 409
            assert "新内容" in str(ok(read("get_asset", asset=aid)))
            assert (
                app.post(
                    path + "/edit/" + aid,
                    json={"op": "favorite", "value": True, "stamp": item["stamp"]},
                ).status_code
                == 409
            )
            new = ok(read("get_asset", asset=aid))
            req = {
                "asset": aid,
                "stamp": new["stamp"],
                "node": "text",
                "body": "建议补充",
                "request_id": "p0",
            }
            assert ok(read("propose_note", **req))["status"] == "submitted_for_review"
            assert ok(read("propose_note", **req))["duplicate"]
            assert ok(app.get(path + "/screen"))["counts"]["review"] == 1
            ok(app.delete(path + "/grants/" + gid))
            assert read("list_assets").status_code == 403
        bundle = app.get(path + "/export")
        assert bundle.status_code == 200
        decoded = ok(
            app.post(
                "/api/restore", files={"file": ("backup.zip", bundle.content)}, data={"name": "新库"}
            )
        )
        assert decoded["verified"] and decoded["counts"]["versions"] == 2
        assert not ok(app.get("/api/" + decoded["id"] + "/grants"))["items"]
        demo = ok(app.post("/api/library", json={"demo": True}))
        assert ok(app.get("/api/" + demo["id"] + "/screen"))["total"] == 10
