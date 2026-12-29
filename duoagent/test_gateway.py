"""网关的路由、额度、权限和回环接入测试。仅用本机替身。"""

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

import billing
import bridge
import desk
import duo
import gateway
import quota
import strategy


class Gateway(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(billing, "DB", self.root / "cash.db"))
        # 被测网关只使用替身，不依赖测试机器是否已安装豆包。
        self.enterContext(patch.object(quota, "binary", return_value=Path(__file__)))
        self.form = {
            "text": "编程社团写一篇文案",
            "role": "auto",
            "via": "pool",
            "limit": 1024,
            "review": True,
            "guide": True,
        }

    def test_quota_filter(self):
        credit = {"unit": "credits", "balance": 75, "remaining": 100}
        row = {"user": "hidden", "agent": "qwenwork", "on": True, "active": True, "windows": [credit]}
        rows = [
            row,
            dict(row, agent="trae-cn", windows=[{"unit": "credits", "remaining": 5.7}]),
            dict(row, agent="unknown"),
        ]
        a = gateway.account_status(rows)
        self.assertEqual(set(a), {"qwenwork", "trae-cn"})
        self.assertEqual(a["qwenwork"]["value"], 75)
        self.assertEqual(a["trae-cn"]["unit"], "%")
        self.assertNotIn("hidden", str(a))
        self.assertFalse(gateway.account_status([dict(row, on=False)]))

    def test_suggestion_freeze(self):
        view = {
            "models": list(gateway.SUBS.values()),
            "accounts": {"qwenwork": {"value": 1}, "trae-cn": {"value": 0.001}},
        }
        with (
            patch.object(gateway, "status", return_value=view),
            patch.object(strategy, "records", return_value=[]),
            patch.object(strategy, "pack_status", return_value={"configured": False, "remaining": 0}),
            patch.object(quota, "night", return_value=False),
        ):
            self.assertEqual([s["via"] for s in desk.preview(self.form)["plan"]], ["qwenwork"] * 2)
            self.assertEqual(desk.propose(dict(self.form, role="code"))["via"], "trae-cn")
            self.assertEqual(gateway.choose("extract", True), "qwen")
            self.assertEqual(gateway.choose("reason", False), "doubao-cli")
            view["accounts"]["qwenwork"]["value"] = 0
            self.assertEqual(desk.propose(self.form)["via"], "doubao-cli")
            view["models"] = []
            self.assertEqual(gateway.choose("test", False), "doubao-cli")

    def test_no_paid_fallback(self):
        tasks = desk.preview(dict(self.form, via="trae-cn"))["tasks"]
        with (
            patch.object(gateway, "health", return_value="locked"),
            patch.object(gateway, "invoke", side_effect=ValueError("无额度")) as call,
            patch.object(duo, "authorize") as api,
        ):
            result = duo.execute(tasks, ["trae-cn"], 2, 2048, 1)
            self.assertFalse(result["accepted"])
            self.assertEqual(call.call_count, 1)
            api.assert_not_called()
            self.assertEqual(desk.ledger()["rows"], [])
            self.assertEqual(result["results"]["check"]["status"], "blocked")

    def test_model_scope(self):
        with (
            patch.object(gateway, "verify"),
            patch.object(gateway, "command", return_value='{"key":"x","models":["*"]}') as cmd,
        ):
            with self.assertRaises(ValueError):
                gateway.issue(["*"])
            cmd.assert_not_called()
            with self.assertRaises(ValueError):
                gateway.issue(["qwenwork/flash"])
        with self.assertRaises(ValueError):
            quota.kind(dict(desk.ROUTES["trae-cn"], base="https://example.org"))
        self.assertNotIn("OPENAI_API_KEY", gateway.environment())

    def test_private_provider(self):
        with desk.Server(0, self.root / "ui.db") as server:
            server.bridge_secret = "test"
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                url = "http://" + server.host + "/v1/chat/completions"
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                auth = {"Content-Type": "application/json", "Authorization": "Bearer test"}
                body = {"model": "doubao-cli", "messages": [{"role": "user", "content": "ping"}]}

                def post(changes, headers):
                    req = urllib.request.Request(
                        url, json.dumps(body | changes).encode(), auth | headers
                    )
                    with opener.open(req, timeout=3) as resp:
                        return resp.read()

                with (
                    patch.object(quota, "run_cli", return_value="pong") as cli,
                    patch.object(quota, "night", return_value=False),
                ):
                    for changes, headers in [
                        ({}, {"Authorization": "Bearer no"}),
                        ({}, {"Origin": "http://evil"}),
                        ({"model": "flash"}, {}),
                        ({"model": "qwen"}, {}),
                        ({"tools": [{}]}, {}),
                        ({"model": "qwenwork/flash"}, {}),
                        ({"messages": []}, {}),
                    ]:
                        with self.assertRaises(urllib.error.HTTPError) as err:
                            post(changes, headers)
                        err.exception.close()
                    cli.assert_not_called()
                    self.assertIn(b"pong", post({}, {}))
                    self.assertIn(b"data: [DONE]", post({"stream": True}, {}))
                    self.assertEqual(cli.call_count, 2)
            finally:
                server.shutdown()
                thread.join()

    def test_unsupported_parts(self):
        with self.assertRaises(ValueError):
            bridge.answer(
                {
                    "model": "doubao-cli",
                    "messages": [{"role": "user", "content": [{"type": "image_url"}]}],
                }
            )
