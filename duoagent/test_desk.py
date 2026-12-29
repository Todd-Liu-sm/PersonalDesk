"""图形工作台离线回归，不请求供应商。"""

import json
import tempfile
import unittest
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event, Thread
from unittest.mock import patch

import billing
import desk
import duo


class Workbench(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "desk.db"
        self.panel = desk.Desk(self.db)
        self.form = {
            "text": "编写一个函数",
            "role": "auto",
            "via": "auto",
            "review": True,
            "limit": 512,
            "guide": True,
        }
        self.enterContext(patch.object(billing, "DB", self.db.with_name("cost.db")))

    def test_suggestion_and_guide(self):
        view = desk.preview(self.form)
        self.assertEqual([r["via"] for r in view["plan"]], ["flash", "critic"])
        self.assertIn("失败处理", view["tasks"]["work"]["task"])
        self.assertGreater(view["micro"], 0)
        self.assertEqual(desk.propose(dict(self.form, text="帮我写封邮件"))["via"], "critic")
        self.assertEqual(desk.propose(dict(self.form, text="生成单元测试"))["role"], "test")
        self.assertEqual(desk.preview(dict(self.form, role="review"))["max_requests"], 1)
        self.assertEqual(desk.ledger()["rows"], [])

    def test_reject_invalid(self):
        for field, value in [
            ("via", "doubao"),
            ("via", "fake"),
            ("limit", True),
            ("limit", 8193),
            ("text", "  "),
            ("guide", 1),
        ]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.panel.prepare(dict(self.form, **{field: value}))
        with self.assertRaises(ValueError):
            self.panel.prepare(dict(self.form, base="http://example.org"))
        self.assertNotIn("apiKey", json.dumps(self.panel.handle("/api/home", {})))

    def test_binding_and_expiry(self):
        key = self.panel.prepare(self.form)["id"]
        with patch.object(duo, "execute") as execute:
            for change in [{"text": "新版本"}, {"via": "pro"}, {"review": False}]:
                with self.assertRaises(ValueError):
                    self.panel.start(key, dict(self.form, **change))
            with self.assertRaises(ValueError):
                self.panel.handle("/api/start", {"id": key, "form": self.form, "confirmed": False})
            with (
                patch.object(desk.time, "monotonic", return_value=10**12),
                self.assertRaises(ValueError),
            ):
                self.panel.start(key, self.form)
            execute.assert_not_called()

    def test_concurrent_clicks_and_failed_replay(self):
        key = self.panel.prepare(self.form)["id"]
        other = self.panel.prepare(self.form)["id"]
        release = Event()
        end = Event()
        save = self.panel.save

        def observe(job):
            save(job)
            if job["state"] == "error":
                end.set()

        def fail(*args, **kwargs):
            release.wait(5)
            raise ValueError("供应商用量未决")

        with (
            patch.object(duo, "execute", side_effect=fail) as execute,
            patch.object(self.panel, "save", observe),
        ):
            try:
                with ThreadPoolExecutor(max_workers=6) as pool:
                    results = list(pool.map(lambda _: self.panel.start(key, self.form), range(10)))
                self.assertEqual(results, [{"id": key}] * 10)
                with self.assertRaises(ValueError):
                    self.panel.start(other, self.form)
            finally:
                release.set()
            self.assertTrue(end.wait(5))
            self.assertEqual(self.panel.get(key)["state"], "error")
            self.panel.start(key, self.form)
            desk.Desk(self.db).start(key, self.form)
            self.assertEqual(execute.call_count, 1)

    def test_confirmed_handoff_with_synthetic_provider(self):
        """按付费分支走完预览、确认、审查和再次打开，外部请求全部替身化。"""
        panel = self.panel
        item = panel.handle("/api/preview", self.form)
        body = {"id": item["id"], "form": self.form, "confirmed": True}
        finished = Event()
        save = panel.save

        def observe(job):
            save(job)
            if job["state"] != "running":
                finished.set()

        def reply(route, prompt, limit, stats, mock):
            self.assertIsNone(mock)
            stats.update(requests=1)
            if route["harness"] == "opencode":
                return "合成产出"
            self.assertIn("合成产出", prompt)
            return "PASS\n已收到上一步"

        with (
            patch.object(duo, "authorize", side_effect=lambda r: r),
            patch.object(duo, "run", side_effect=reply) as worker,
            patch.object(panel, "save", observe),
        ):
            ref = panel.handle("/api/start", body)
            self.assertTrue(finished.wait(5))
            self.assertEqual(panel.handle("/api/start", body), ref)
            self.assertEqual(worker.call_count, 2)
        job = desk.Desk(self.db).handle("/api/job", ref)
        self.assertEqual((job["state"], job["requests"], job["demo"]), ("ok", 2, False))
        self.assertEqual(job["results"]["work"]["output"], "合成产出")

    def test_restart_preserves_partial_work(self):
        job = {
            "id": "x",
            "state": "running",
            "results": {"work": {"status": "ok", "output": "保留"}, "check": {"status": "running"}},
        }
        self.panel.save(job)
        after = desk.Desk(self.db).get("x")
        self.assertEqual(after["results"]["work"]["output"], "保留")
        self.assertEqual(after["state"], "interrupted")
        self.assertEqual(after["results"]["check"]["status"], "interrupted")

    def test_no_cross_origin(self):
        with desk.Server(0, self.db) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = "http://" + server.host
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                headers = {"Content-Type": "application/json", "X-Duo": server.token, "Origin": base}
                for extra in [
                    {"Host": "elsewhere.test"},
                    {"Origin": "https://other.test"},
                    {"X-Duo": "x"},
                    {"Content-Type": "text/plain"},
                ]:
                    req = urllib.request.Request(base + "/api/home", b"{}", headers | extra)
                    with self.assertRaises(urllib.error.HTTPError) as err:
                        opener.open(req, timeout=3)
                    self.assertEqual(err.exception.code, 403)
                    err.exception.close()
                req = urllib.request.Request(base + "/api/home", b"{}", headers)
                with opener.open(req, timeout=3) as resp:
                    self.assertEqual(json.load(resp)["history"], [])
                for target in ["/routes.json", "/../providers.py", "/api/home"]:
                    with self.assertRaises(urllib.error.HTTPError) as err:
                        opener.open(base + target, timeout=3)
                    err.exception.close()
            finally:
                server.shutdown()
                thread.join()
