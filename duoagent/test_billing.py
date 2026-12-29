"""仅合成数据和临时账本，无外网请求。"""

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import billing as b
import reconcile
import workers
from providers import CONFIG


class Billing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(b, "DB", Path(tmp.name) / "test.db"))
        self.clock = self.enterContext(patch.object(b, "now"))
        self.clock.return_value = datetime(2026, 12, 26, 10, tzinfo=b.BEIJING)
        self.route = dict(CONFIG["routes"]["flash"], key="synthetic-only")
        self.reply = {
            "model": "synthetic",
            "id": "case",
            "usage": {
                "prompt_tokens": 110,
                "prompt_cache_hit_tokens": 100,
                "prompt_cache_miss_tokens": 10,
                "completion_tokens": 2,
            },
        }

    def book(self):
        return b.reserve(self.route, 100, 10)

    def test_cache_and_duplicate(self):
        ticket = self.book()
        b.settle(ticket, self.reply, 10)
        with self.assertRaises(ValueError):
            b.settle(ticket, self.reply, 10)
        with b.transaction() as db:
            self.assertEqual(b.totals(db, "2026-12-26")["day_micro"], 40)
        self.assertEqual(b.mark(0, 20000, 1)["status"], "match")
        self.assertEqual(b.mark(0, 0, 10000000)["status"], "unresolved")
        self.assertEqual(b.mark(0, 99999999, 100)["status"], "mismatch")
        self.assertFalse(b.peak(self.clock.return_value))
        self.assertTrue(b.peak(self.clock.return_value.replace(day=25)))

    def test_concurrent(self):
        def try_once(_):
            try:
                return self.book()
            except ValueError:
                return None

        with patch.object(b, "DAY", 2328), ThreadPoolExecutor(max_workers=6) as pool:
            self.assertEqual(list(pool.map(try_once, range(12))).count(1), 1)

    def test_statement(self):
        b.settle(self.book(), self.reply, 10)
        local = reconcile.summary(1, 1)
        bill = {"synthetic": {"requests": 1, "hit": 100, "miss": 10, "output": 2, "cny": "0.00002"}}
        self.assertEqual(b.Decimal(reconcile.compare(local, bill)["synthetic"]), 0)
        self.assertEqual(reconcile.quote(local["synthetic"], ("0.02", "1", "4")), b.Decimal("0.00002"))
        bill["synthetic"]["miss"] += 1
        with self.assertRaises(ValueError):
            reconcile.compare(local, bill)
        with self.assertRaises(ValueError):
            reconcile.summary(1, 2)

    def test_audit_window(self):
        with b.audit_window() as first:
            with self.assertRaises(ValueError), b.audit_window():
                self.fail()
            with patch.object(b, "_owner", None), self.assertRaises(ValueError):
                self.book()
            b.settle(self.book(), self.reply, 10)
        self.book()
        self.assertEqual(b.mark(first, 20000, 1, 1)["status"], "match")
        with self.assertRaises(ValueError), b.audit_window():
            self.fail()

    def test_measure_without_real_requests(self):
        with (
            patch.object(b, "balance", side_effect=[b.Decimal("2.00000"), b.Decimal("1.99998")]),
            patch.object(b, "sleep"),
            patch("builtins.print"),
            b.audit(self.route) as report,
        ):
            b.settle(self.book(), self.reply, 10)
        self.assertEqual(report["status"], "match")

    def test_month_and_rollover(self):
        with patch.object(b, "MONTH", 2330):
            ticket = self.book()
            self.clock.return_value = self.clock.return_value.replace(day=27)
            b.settle(ticket, self.reply, 10)
            self.clock.return_value = self.clock.return_value.replace(day=28)
            with self.assertRaises(ValueError):
                self.book()
            self.clock.return_value = self.clock.return_value.replace(year=2027, month=1, day=1)
            self.assertEqual(self.book(), 2)

    def test_bad_usage(self):
        for bad in (True, -1, 5):
            self.reply["usage"]["prompt_cache_hit_tokens"] = bad
            with self.assertRaises(ValueError):
                b.settle(self.book(), self.reply, 10)
        self.assertEqual(b.mark(0, 0, 100)["status"], "pending")

    def test_no_send_and_timeout(self):
        with patch("workers.urllib.request.build_opener") as opener:
            with self.assertRaises(ValueError):
                workers.request_model(dict(self.route, base="https://invalid.example"), [], 10)
            with self.assertRaises(ValueError):
                workers.request_model(dict(self.route, model="unknown"), [], 10)
            opener.assert_not_called()
            opener.return_value.open.side_effect = TimeoutError
            with self.assertRaises(TimeoutError):
                workers.request_model(self.route, [{"role": "user", "content": "private-case"}], 10)
        self.assertEqual(b.mark(0, 0, 100)["status"], "pending")
        for text in (b"private-case", b"synthetic-only"):
            self.assertNotIn(text, b.DB.read_bytes())
