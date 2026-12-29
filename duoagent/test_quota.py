"""订阅只用指定的官方客户端，免费时段和支出边界均离线验证。"""

import io
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import billing
import desk
import duo
import quota
import workers


class Quota(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(temp)
        self.enterContext(patch.object(billing, "DB", self.root / "calls.db"))
        self.clock = self.enterContext(patch.object(billing, "now"))
        self.at(6, 59)
        self.enterContext(patch.dict(desk.ROUTES["qwen"], base="https://fixture.invalid/v1"))
        self.enterContext(patch.dict(quota.QWEN, base="https://fixture.invalid/v1"))
        self.form = {
            "text": "写一篇中文稿件",
            "role": "write",
            "via": "quota",
            "limit": 512,
            "review": True,
            "guide": True,
        }

    def at(self, hour, minute=0):
        self.clock.return_value = datetime(2026, 12, 27, hour, minute, tzinfo=billing.BEIJING)

    def test_unconfigured_endpoint(self):
        with patch.dict(desk.ROUTES["qwen"], base="https://example.invalid/v1"), patch.dict(
            quota.QWEN, base="https://example.invalid/v1"
        ):
            with self.assertRaisesRegex(ValueError, "默认停用"):
                quota.preflight(desk.ROUTES["qwen"])
            self.assertNotEqual(desk.propose(self.form)["via"], "qwen")

    def test_beijing_window(self):
        for hour, minute, allowed in [
            (22, 59, False),
            (23, 0, True),
            (0, 0, True),
            (6, 59, True),
            (7, 0, False),
        ]:
            self.at(hour, minute)
            plan = desk.preview(self.form)
            self.assertEqual(quota.night(), allowed)
            self.assertEqual(plan["micro"], 0)
            self.assertEqual(
                [s["via"] for s in plan["plan"]], ["qwen" if allowed else "doubao-cli"] * 2
            )
        for role in ("code", "test"):
            self.assertEqual(desk.propose(dict(self.form, role=role))["via"], "doubao-cli")

    def test_writing_about_programming(self):
        form = dict(self.form, role="auto", text="为编程社团写一则 100 字以内的招新文案。")
        task = desk.propose(form)
        self.assertEqual((task["role"], task["via"], task["reviewer"]), ("write", "qwen", "qwen"))
        self.assertEqual(desk.propose(dict(form, text="实现文案生成函数"))["role"], "code")
        self.at(12)
        self.assertEqual(desk.propose(form)["via"], "doubao-cli")

    def test_no_silent_reroute(self):
        panel = desk.Desk(self.root / "ui.db")
        ticket = panel.prepare(self.form)
        self.at(7)
        with patch.object(duo, "execute") as run, self.assertRaisesRegex(ValueError, "免费千问"):
            panel.start(ticket["id"], self.form)
        run.assert_not_called()
        self.assertFalse(desk.preview(dict(self.form, via="qwen"))["available"])

    def test_free_at_network_boundary(self):
        route = dict(desk.ROUTES["qwen"], key="placeholder")
        with patch.object(workers.urllib.request, "build_opener") as opener:
            self.at(13)
            with self.assertRaises(ValueError):
                workers.request_model(route, [], 10)
            for wrong in [dict(route, base="https://invalid.example"), dict(route, model="other")]:
                with self.assertRaises(ValueError):
                    workers.request_model(wrong, [], 10)
            opener.assert_not_called()
            self.at(23)
            opener.return_value.open.return_value = io.BytesIO(b'{"choices":[]}')
            self.assertEqual(workers.request_model(route, [], 10), {"choices": []})
        book = desk.ledger()
        self.assertEqual(book["day_micro"], 0)
        self.assertEqual(book["rows"], [])
        self.assertEqual(book["quota"][0]["kind"], "free")

    def test_credit_only(self):
        for via in ("doubao-cli", "trae-code", "trae-glm"):
            plan = desk.preview(dict(self.form, via=via))
            self.assertEqual([s["via"] for s in plan["plan"]], [via, via])
            self.assertEqual(plan["kind"], "credits")
            self.assertEqual(plan["micro"], 0)
            self.assertEqual(plan["plan"][0]["unit"], "characters")
            with (
                patch.object(duo, "authorize") as api,
                patch.object(duo, "run") as cash,
                patch.object(quota, "binary", return_value=Path(__file__)),
                patch.object(quota, "run_cli", side_effect=ValueError("积分不足")) as worker,
            ):
                result = duo.execute(plan["tasks"], [via], 2, 1024, 1)
                self.assertEqual(result["results"]["check"]["status"], "blocked")
                api.assert_not_called()
                cash.assert_not_called()
                self.assertEqual(worker.call_count, 1)

    def test_cli_identity_and_output_limit(self):
        route = desk.ROUTES["trae-code"]
        for wrong in [dict(route, base="https://invalid.example"), dict(route, model="another")]:
            with self.assertRaises(ValueError):
                quota.preflight(wrong)
        args = quota.command(route, self.root)
        self.assertIn("read-only", args)
        self.assertIn("--ignore-user-config", args)
        with (
            patch.object(quota, "binary", return_value=Path(__file__)),
            patch.object(quota, "doubao_acp", return_value="1234567890"),
            self.assertRaisesRegex(ValueError, "超出限定"),
        ):
            quota.run_cli(desk.ROUTES["doubao-cli"], "测试", 8, {"requests": 1})
        self.assertEqual(desk.ledger()["quota"][0]["state"], "uncertain")

    def acp(self, event, mode="default", stop="end_turn", model="seed-2-2-preview"):
        def result(i, data):
            return {"id": i, "result": data}

        data = [
            result(1, {"protocolVersion": 1}),
            result(
                2,
                {
                    "sessionId": "abc",
                    "modes": {"currentModeId": mode},
                    "models": {"currentModelId": model},
                },
            ),
            event,
            result(3, {"stopReason": stop}),
        ]
        raw = b"".join(json.dumps({"jsonrpc": "2.0", **p}).encode() + b"\n" for p in data)
        out = io.BytesIO()
        return quota.doubao_turn(io.BytesIO(raw), out, self.root, "测试", {}, "seed-2-2-preview")

    def test_acp_text_only(self):
        chunk = {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "仅文字"}}
        event = {"method": "session/update", "params": {"sessionId": "abc", "update": chunk}}
        self.assertEqual(self.acp(event), "仅文字")
        with self.assertRaises(ValueError):
            self.acp(event, model="unknown")
        with self.assertRaises(ValueError):
            self.acp(event, mode="auto")
        with self.assertRaises(ValueError):
            self.acp(event, stop="cancelled")
        for bad in [
            {"method": "session/request_permission", "id": 7},
            dict(event, params={"sessionId": "abc", "update": {"sessionUpdate": "tool_call"}}),
            dict(event, params={"sessionId": "wrong", "update": chunk}),
        ]:
            with self.assertRaises(ValueError):
                self.acp(bad)
