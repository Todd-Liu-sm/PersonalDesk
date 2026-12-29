"""验证目录变化、低成本限制、暂停与上线，全部用本机合成目录。"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import billing
import catalog
import control
import desk
import discovery
import duo
import gateway
import quota
import strategy
import timeline


class Discovery(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(billing, "DB", root / "cash.db"))
        self.enterContext(patch.object(strategy, "TRIALS", root / "trials"))
        self.now = billing.now()
        self.model = "qwenwork/demo-4-flash"
        self.view = {"models": [self.model], "accounts": {"qwenwork": {"value": 50}}}

    def test_scope(self):
        for m in [
            "qwenwork/evil/flash",
            "other/flash",
            "qwenwork/pro-flash",
            "doubao-cli/abc-flash-max",
            "trae-cn/flash,all",
            "qwenwork/flash\n",
        ]:
            self.assertFalse(catalog.eligible(m))
        self.assertTrue(catalog.eligible(self.model))
        self.assertTrue(discovery.reserve("sample"))
        self.assertFalse(discovery.reserve("sample"))

    def test_restore(self):
        old = {"inventory": {"qwenwork": [self.model]}, "active": [self.model]}
        state = discovery.update(old, {}, self.now)
        self.assertEqual(state["active"], [self.model])
        self.assertIn("qwenwork", state["missing"])
        state = discovery.update(old, {"qwenwork": ["qwenwork/x-lite"]}, self.now)
        self.assertFalse(state["active"])
        self.assertEqual(state["new"], ["qwenwork/x-lite"])

    def test_promotion_and_control(self):
        with (
            patch.dict(duo.CONFIG["routes"]),
            patch.dict(gateway.SUBS),
            patch.dict(gateway.MODELS),
            patch.dict(quota.CLI_MODELS, magpie=(gateway.BASE, set(gateway.SUBS.values()))),
            patch.object(catalog, "read", return_value={"active": [self.model]}),
        ):
            catalog.sync(duo.CONFIG, gateway, quota)
            via = catalog.alias(self.model)
            self.assertEqual(quota.kind(duo.CONFIG["routes"][via]), "credits")

            def select():
                return strategy.select("code", [via], self.view)

            with self.assertRaises(ValueError):
                select()
            ticket = strategy.log(via, "code", "guided", 1, True)
            strategy.judge(ticket, True)
            self.assertEqual(select()["via"], via)
            control.change({"via": via, "pause": True})
            with self.assertRaises(ValueError):
                select()
            control.change({"via": via, "pause": False})
            self.assertEqual(select()["via"], via)
            self.assertEqual(timeline.recent(1)["events"][0]["stage"], "已恢复")

    def test_idle(self):
        with (
            desk.Server(0, billing.DB.with_name("demo.db")) as server,
            patch.object(gateway, "stop") as stop,
        ):
            server.managed = True
            server.keep_until = 1
            server.desk.active = "work"
            server.service_actions()
            stop.assert_not_called()
            server.desk.active = None
            server.service_actions()
            stop.assert_called_once()

    def test_cycle(self):
        root = billing.DB.parent
        state = root / "state.json"
        original = catalog.read
        responses = []

        def answer(via, role, variant):
            r = duo.CONFIG["routes"][via]
            responses.append(role)
            return {
                "via": via,
                "model": r["model"],
                "harness": r["harness"],
                "role": role,
                "variant": variant,
                "seconds": 1,
                "ok": True,
                "score": 1,
                "cost": 0.001,
                "unit": "积分",
                "at": self.now.isoformat(),
            }

        with (
            patch.object(catalog, "ROOT", root),
            patch.object(catalog, "STATE", state),
            patch.object(catalog, "read", side_effect=lambda file=state: original(file)),
            patch.object(discovery, "PAUSE", root / "pause"),
            patch.object(discovery.trials, "ROOT", strategy.TRIALS),
            patch.object(discovery.trials, "sample", side_effect=answer),
            patch.object(discovery, "inventory", return_value={"qwenwork": [self.model]}),
            patch.object(gateway, "health", return_value="locked"),
            patch.object(gateway, "list_models", return_value=[self.model]),
            patch.dict(duo.CONFIG["routes"]),
            patch.dict(gateway.SUBS),
            patch.dict(gateway.MODELS),
            patch.dict(quota.CLI_MODELS, magpie=(gateway.BASE, set(gateway.SUBS.values()))),
            patch("builtins.print"),
        ):
            discovery.run("test", False)
            discovery.run("test2", False)
            self.assertEqual(responses, ["extract", "code"])
            self.assertEqual(catalog.read()["active"], [self.model])
            via = catalog.alias(self.model)
            self.assertEqual(strategy.select("code", [via], self.view)["via"], via)
            with self.assertRaises(ValueError):
                strategy.select("test", [via], self.view)
