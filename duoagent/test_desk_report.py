"""共享任务回报失败不得导致重复消费。只使用模拟执行结果和临时账本。"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import auto
import billing
import desk_report


class Reporting(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(billing, "DB", root / "billing.sqlite3"))
        self.send = self.enterContext(patch.object(desk_report, "send", return_value=True))
        self.task = str(uuid4())
        self.route = {"harness": "fixture", "model": "model-test"}

    def test_linked(self):
        self.assertIsNone(desk_report.start(None, None, None, "abc", "review", self.route))
        self.assertFalse(self.send.called)
        link = desk_report.start(self.task, "root", "opencode", "job", "review", self.route)
        self.assertEqual(self.send.call_args.args[2], "running")
        result = {"status": "ok", "output": "PRIVATE-BODY", "usage": {"total_tokens": 50}}
        status = desk_report.finish(link, result, 15)
        self.assertTrue(status["desk"]["linked"])
        self.assertEqual(self.send.call_args.args[2], "waiting")
        self.assertEqual(self.send.call_args.args[1]["tokens"], 50)
        self.assertNotIn("PRIVATE-BODY", json.dumps(self.send.call_args.args))
        self.assertTrue(desk_report.judged(15, True)["desk"]["reported"])
        self.assertEqual(self.send.call_args.args[2], "done")
        self.assertEqual(self.send.call_args.args[1]["parent"], "root")
        self.assertNotIn("PRIVATE-BODY", json.dumps(self.send.call_args.args))
        self.assertEqual(desk_report.judged(99, True), {})

    def test_disabled_before_call(self):
        self.send.return_value = False
        with patch.object(auto.duo, "execute") as execute:
            with self.assertRaisesRegex(ValueError, "未发送"):
                desk_report.start(self.task, None, "codex", "job", "review", self.route)
            execute.assert_not_called()

    def test_lose_permission(self):
        link = desk_report.start(self.task, None, "dsh", "job", "test", self.route)
        self.send.return_value = False
        with patch.object(auto.duo, "execute") as execute:
            status = desk_report.finish(link, {"status": "ok"}, 17)
            self.assertFalse(status["desk"]["reported"])
            self.assertFalse(desk_report.judged(17, False)["desk"]["reported"])
            execute.assert_not_called()


if __name__ == "__main__":
    unittest.main()
