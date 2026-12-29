"""合成对照只用于验证选择逻辑，不写入正式记录。"""

import unittest

import duo


class Routing(unittest.TestCase):
    def setUp(self):
        def entry(via, cost):
            route = duo.CONFIG["routes"][via]
            return {
                **{k: route[k] for k in ("model", "base", "harness")},
                "model_version": "test",
                "harness_version": "test",
                "effort": "off",
                "trials": [
                    {
                        "case": n,
                        "dispatch": 1,
                        "execution": cost,
                        "review": 1,
                        "rework": 0,
                        "accepted": True,
                    }
                    for n in ("a", "b", "c")
                ],
            }

        self.policy = {
            "role": "code",
            "minimum_pass_percent": 60,
            "currency": "CNY",
            "local": True,
            "mock": False,
            "routes": {"flash": entry("flash", 18), "critic": entry("critic", 8)},
        }
        self.task = {"id": "x", "role": "code", "task": "合成"}
        self.candidate = self.policy["routes"]["critic"]["trials"]

    def pick(self, allowed=("flash", "critic")):
        task = duo.plan({"tasks": [self.task]}, {"code": self.policy}, allowed)["x"]
        self.assertNotIn("comparison", duo.prompt_for(task, {}))
        return task["via"]

    def test_total_cost_and_quality(self):
        self.assertEqual(self.pick(), "critic")
        self.candidate[0]["accepted"] = False
        self.assertEqual(self.pick(), "critic")
        self.candidate[1]["rework"] = 11
        self.assertEqual(self.pick(), "flash")
        self.candidate[1]["rework"] = 0
        self.policy["minimum_pass_percent"] = 80
        self.assertEqual(self.pick(), "flash")

    def test_scope(self):
        self.assertEqual(self.pick(["flash"]), "flash")
        self.task["via"] = "flash"
        self.assertEqual(self.pick(), "flash")

    def test_no_automatic_upgrade(self):
        baseline = self.policy["routes"]["flash"]["trials"]
        for row in baseline:
            row["accepted"] = False
        with self.assertRaisesRegex(ValueError, "不能自动切换"):
            self.pick()
        baseline[0]["accepted"] = True
        self.candidate[0]["execution"] = 200
        with self.assertRaisesRegex(ValueError, "不能自动切换"):
            self.pick()

    def test_bad_evidence(self):
        for field, value in (("case", "other"), ("case", "a"), ("execution", None), ("review", -1)):
            row = self.candidate[1]
            old = row[field]
            row[field] = value
            with self.assertRaises(ValueError):
                self.pick()
            row[field] = old
        self.policy["mock"] = True
        with self.assertRaises(ValueError):
            self.pick()
