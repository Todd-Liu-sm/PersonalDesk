"""仅使用模拟读数、临时账本和合成任务。"""

import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import auto
import billing
import gateway
import quota
import strategy
import trials
import zhipu


class Strategy(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(billing, "DB", root / "bill.db"))
        self.enterContext(patch.object(strategy, "TRIALS", root))
        self.config = {
            "model": "【实名认证】500万GLM-5.3-Flash体验包",
            "tokens": 8000,
            "expiry": (billing.now().date() + timedelta(days=2)).isoformat(),
            "protected": "stub",
        }
        self.enterContext(patch.object(zhipu, "read", return_value=self.config))
        self.pack = strategy.pack_status()
        self.view = {
            "models": list(gateway.SUBS.values()),
            "accounts": {"qwenwork": {"value": 2000}, "trae-cn": {"value": 95}},
        }
        self.route = strategy.ROUTES["glm-pack"]

    def test_expiry_and_identity(self):
        with billing.transaction() as db:
            for cfg in [
                dict(self.config, expiry=billing.now().date().isoformat()),
                dict(self.config, model="GLM-5.3-FlashX"),
            ]:
                self.assertEqual(zhipu.available(db, cfg, billing.now()), 0)
        self.assertEqual(quota.kind(strategy.ROUTES["glm"]), "glm-free")
        self.assertEqual(quota.kind(dict(self.route, base="https://example.org")), "cash")
        with self.assertRaises(ValueError):
            zhipu.reserve(dict(self.route, model="glm-5.3-flashx"), 50, 50)

    def test_pack_hold(self):
        ticket = zhipu.reserve(self.route, 300, 4000)
        self.assertEqual(strategy.pack_status()["remaining"], 2676)
        with self.assertRaises(ValueError):
            zhipu.reserve(self.route, 300, 4000)
        with self.assertRaises(ValueError):
            zhipu.settle(ticket, {}, 4000)
        self.assertEqual(strategy.pack_status()["remaining"], 2676)
        answer = {
            "model": zhipu.PACK,
            "usage": {"prompt_tokens": 100, "completion_tokens": 200, "total_tokens": 300},
        }
        zhipu.settle(ticket, answer, 4000)
        self.assertEqual(strategy.pack_status()["remaining"], 7700)
        self.assertEqual(strategy.pack_status()["risk"], 640)
        with self.assertRaises(ValueError):
            zhipu.settle(ticket, answer, 4000)
        with patch.object(zhipu, "MAX_RISK", 700), self.assertRaises(ValueError):
            zhipu.reserve(self.route, 10, 1)

    def record(self, via, latency=1, cost=None, variant="guided", role="code"):
        ticket = strategy.log(via, role, variant, latency, True, cost)
        strategy.judge(ticket, True)
        return ticket

    def rank(self, allowed=None, night=False, role="code"):
        return strategy.rank(role, self.view, strategy.records(), self.pack, night, allowed)["via"]

    def test_speed_cost_and_feedback(self):
        self.record("qwenwork", 10, 0.1)
        other = self.record("trae-cn", 2, 0.001, "base")
        self.assertEqual(self.rank(), "trae-cn")
        self.view["accounts"]["trae-cn"]["value"] = 0.01
        self.assertEqual(self.rank(), "qwenwork")
        self.view["accounts"]["trae-cn"]["value"] = 95
        strategy.judge(other, False)
        self.assertEqual(self.rank(), "qwenwork")
        with self.assertRaises(ValueError):
            self.rank(["trae-cn", "flash"])
        strategy.log("qwenwork", "review", "guided", 1, False)
        with self.assertRaises(ValueError):
            self.rank(["qwenwork"])

    def test_role_and_night(self):
        self.record("glm-pack", role="test")
        with self.assertRaises(ValueError):
            self.rank(["glm-pack"])
        self.assertEqual(self.rank(["glm-pack"], role="test"), "glm-pack")
        self.assertEqual(self.rank(night=True, role="write"), "qwen")
        strategy.log("qwen", "write", "guided", 2, False)
        self.assertEqual(self.rank(night=True, role="write"), "qwenwork")
        with self.assertRaises(ValueError):
            self.rank(["qwen"], night=False, role="write")

    def test_snapshot_ttl(self):
        gateway.quota_cache(self.view)
        self.assertEqual(gateway.quota_cache(), self.view)
        with patch.object(gateway.time, "time", return_value=10**10):
            self.assertIsNone(gateway.quota_cache())

    def test_trial_and_no_replay(self):
        self.assertEqual(trials.score("code", "h*60+m >= 1410 or h*60+m < 375"), 1)
        self.assertEqual(trials.score("code", "print(h)"), 0)
        self.assertEqual(trials.score("extract", '{"A":9,"C":false,"B":null}'), 0)
        self.record("glm-pack")
        c = auto.recommend("编写函数", "auto", ["glm-pack"], self.view)
        with patch.object(auto.duo, "execute", side_effect=ValueError("模拟失败")) as run:
            result = auto.dispatch("编写函数", c, 512, self.view)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(result["status"], "error")
        with self.assertRaises(ValueError):
            strategy.judge(result["ticket"], True)
