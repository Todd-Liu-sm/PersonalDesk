"""离线验证，真实 CLI 只连接本机模拟服务。"""

import json
import unittest
from pathlib import Path
from unittest.mock import patch

import duo
from workers import acp_text


class Workflow(unittest.TestCase):
    def setUp(self):
        self.spec = json.loads(Path(__file__).with_name("example.json").read_bytes())

    def test_preflight(self):
        tasks = duo.plan(self.spec)
        with patch.object(duo, "authorize") as auth:
            for allowed, calls, total in [
                (["flash"], 2, 1024),
                (["flash", "critic"], 1, 1024),
                (["flash", "critic"], 2, 1023),
            ]:
                with self.assertRaises(ValueError):
                    duo.execute(tasks, allowed, calls, total, 1)
            auth.assert_not_called()

    def test_bad_dependencies(self):
        self.spec["tasks"][0]["needs"] = ["audit"]
        with self.assertRaises(ValueError):
            duo.plan(self.spec)

    def test_reject(self):
        self.spec["tasks"].append(
            {"id": "deliver", "role": "write", "task": "交付", "needs": ["audit"]}
        )
        with patch.object(duo, "run", side_effect=["return n", "FAIL\n遗漏乘法"]) as call:
            report = duo.execute(duo.plan(self.spec), ["flash", "critic", "qwen"], 3, 2048, 1, True)
            self.assertEqual(call.call_count, 2)
            self.assertFalse(report["accepted"])
            self.assertEqual(report["results"]["deliver"]["status"], "blocked")

    def test_workers(self):
        def reply(messages):
            data = str(messages)
            if "独立审查" in data:
                return "PASS\n验证通过" if "合成交接标记" in data else "FAIL"
            return "合成交接标记" if "整数" in data else "缺少材料"

        report = duo.execute(duo.plan(self.spec), ["flash", "critic"], 2, 1024, 1, reply)
        self.assertTrue(report["accepted"], report)
        self.assertEqual(report["requests"], 0)

    def test_acp_handoff(self):
        self.spec["tasks"][0]["via"] = "flash-acp"

        def reply(messages):
            if "独立审查" in str(messages):
                return "PASS" if "合成结果甲" in str(messages) else "FAIL"
            return "合成结果甲"

        report = duo.execute(duo.plan(self.spec), ["flash-acp", "critic"], 2, 1024, 1, reply)
        self.assertTrue(report["accepted"], report)
        self.assertEqual(report["requests"], 0)

    def test_acp_rejects_incomplete_or_mixed_turns(self):
        start = {"result": {"sessionId": "s", "configOptions": [{"id": "model", "currentValue": "duo/x"}]}}
        turn = {"id": 2, "method": "session/prompt", "params": {"sessionId": "s"}}
        end = {"id": 2, "result": {"stopReason": "end_turn"}}
        for tail in [
            [], [turn, end], [{"id": 2, "result": {"stopReason": "cancelled"}}],
            [{"method": "session/request_permission"}, end],
            [{"params": {"sessionId": "t", "update": {"sessionUpdate": "agent_message_chunk"}}}, end],
            [{"id": 3, "result": end["result"]}],
        ]:
            events = [start, turn, *tail]
            with self.assertRaises(ValueError):
                acp_text("\n".join(json.dumps(dict(e, jsonrpc="2.0")) for e in events), "x")

    def test_parallel(self):
        self.spec["tasks"][1]["needs"] = []
        self.spec["tasks"][1]["via"] = "qwen"
        self.spec["tasks"].append(
            {"id": "final", "role": "write", "via": "glm", "task": "整合", "needs": ["impl", "audit"]}
        )

        def reply(messages):
            data = str(messages)
            if "整合" in data:
                return "成功" if "first" in data and "second" in data else "失败"
            return "PASS\nsecond" if "独立审查" in data else "first"

        report = duo.execute(duo.plan(self.spec), ["flash", "qwen", "glm"], 3, 2048, 2, reply)
        self.assertTrue(report["accepted"], report)
        self.assertEqual(report["results"]["final"]["output"], "成功")


if __name__ == "__main__":
    unittest.main()
