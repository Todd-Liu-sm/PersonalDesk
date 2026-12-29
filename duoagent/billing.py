"""DuoAgent 共享账本。预算按高峰价占用，核账按实际时段另算。"""

import json
import os
import sqlite3
import urllib.request
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from time import sleep
from uuid import uuid4

_owner = None

BEIJING = timezone(timedelta(hours=8))
DB = Path.home() / ".duoagent" / "billing.sqlite3"
DAY, MONTH = 5_000_000, 100_000_000
BASE = "https://api.deepseek.com/v1"
# 2026-12-26 高峰价，微元/token。缓存命中价按百分之一微元记录。
PRICES = {"deepseek-v4-flash": (4, 2, 8), "deepseek-v4-pro": (30, 9, 27)}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def now():
    return datetime.now(BEIJING)


@contextmanager
def transaction():
    DB.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(DB, timeout=10)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS calls (
            id INTEGER PRIMARY KEY, started TEXT NOT NULL, finished TEXT,
            service TEXT, model TEXT, harness TEXT, actual TEXT, request_id TEXT,
            reserved INTEGER, held INTEGER, hit INTEGER, miss INTEGER, output INTEGER,
            expected_nano INTEGER, observed_nano INTEGER, audit TEXT)""")
        db.execute("CREATE TABLE IF NOT EXISTS audit_lock (owner TEXT PRIMARY KEY)")
        yield db


def totals(db, date):
    # 未决请求和跨日请求在可能涉及的两个周期均占用额度。
    def used(start):
        return db.execute(
            "SELECT coalesce(sum(held),0) FROM calls WHERE finished IS NULL OR finished>=?",
            (start,),
        ).fetchone()[0]

    return {"day_micro": used(date), "month_micro": used(date[:7])}


def check_price(route):
    if route["base"] != BASE or route["model"] not in PRICES:
        raise ValueError("该服务或模型尚未核定价格，未发请求")


def estimate_reservation(route, size, limit):
    check_price(route)
    model = route["model"]
    if type(limit) is not int or not 0 < limit <= 384000 or not 0 < size <= 96000:
        raise ValueError("无效请求上限")
    _, inp, out = PRICES[model]
    return (size + 1024) * inp + limit * out


def reserve(route, size, limit):
    amount = estimate_reservation(route, size, limit)
    model = route["model"]
    with transaction() as db:
        lock = db.execute("SELECT owner FROM audit_lock").fetchone()
        if lock and lock[0] != _owner:
            raise ValueError("另一个进程正在对账，未发请求")
        stamp = now()
        used = totals(db, stamp.date().isoformat())
        if used["day_micro"] + amount > DAY or used["month_micro"] + amount > MONTH:
            raise ValueError("超过北京时间日或月研发预算，未发请求")
        return db.execute(
            """INSERT INTO calls(started,service,model,harness,reserved,held)
               VALUES(?,?,?,?,?,?)""",
            (stamp.isoformat(), BASE, model, route["harness"], amount, amount),
        ).lastrowid


def peak(t):
    # 工作日法定假期保守按高峰估，账单差异留待核对。
    return t.weekday() < 5 and (9 <= t.hour < 12 or 14 <= t.hour < 18)


def settle(ticket, result, limit):
    usage = result.get("usage") or {}
    prompt, out, hit, miss = (
        usage.get(k)
        for k in (
            "prompt_tokens",
            "completion_tokens",
            "prompt_cache_hit_tokens",
            "prompt_cache_miss_tokens",
        )
    )
    if not (
        all(type(x) is int and x >= 0 for x in (prompt, out, hit, miss))
        and prompt == hit + miss
        and prompt > 0
        and out <= limit
    ):
        raise ValueError("用量不完整或异常，保留预占待核")
    with transaction() as db:
        row = db.execute("SELECT * FROM calls WHERE id=? AND finished IS NULL", (ticket,)).fetchone()
        if not row:
            raise ValueError("无对应预占或重复结算")
        end = now()
        high = peak(datetime.fromisoformat(row["started"])) or peak(end)
        cached, inp, output = PRICES[row["model"]]
        nano = hit * cached * 10 + (miss * inp + out * output) * 1000
        held = (nano + 999) // 1000
        db.execute(
            """UPDATE calls SET finished=?, actual=?, request_id=?, held=?, hit=?, miss=?,
               output=?, expected_nano=? WHERE id=?""",
            (
                end.isoformat(),
                result.get("model"),
                result.get("id"),
                held,
                hit,
                miss,
                out,
                nano if high else nano // 2,
                ticket,
            ),
        )
    if held > row["reserved"]:
        raise ValueError("计费用量超出预占，已记录并停止")


def balance(route):
    if route["base"] != BASE:
        raise ValueError("仅支持官方余额查询")
    req = urllib.request.Request(
        "https://api.deepseek.com/user/balance", headers={"Authorization": "Bearer " + route["key"]}
    )
    with urllib.request.build_opener(NoRedirect).open(req, timeout=15) as response:
        info = json.loads(response.read(16384))
    (cny,) = [i for i in info["balance_infos"] if i["currency"] == "CNY"]
    amount = Decimal(cny["total_balance"])
    if not amount.is_finite() or amount < 0:
        raise ValueError("余额格式异常")
    return amount


def mark(first, delta, precision, last=None):
    with transaction() as db:
        rows = db.execute(
            "SELECT * FROM calls WHERE id>? AND id<=coalesce(?,id) ORDER BY id", (first, last)
        ).fetchall()
        if not rows:
            return {"requests": 0}
        pending = any(r["finished"] is None for r in rows)
        expected = sum(r["expected_nano"] or 0 for r in rows)
        status = (
            "pending"
            if pending
            else (
                "match"
                if delta == expected and expected > 0
                else "unresolved"
                if abs(delta - expected) < precision
                else "mismatch"
            )
        )
        db.execute(
            "UPDATE calls SET audit=?, observed_nano=? WHERE id=?",
            (f"{first + 1}-{rows[-1]['id']} {status}", delta, rows[-1]["id"]),
        )
        return {
            "requests": len(rows),
            "status": status,
            "expected_nano": expected,
            "delta_nano": delta,
            "resolution_nano": precision,
            "models": sorted({r["actual"] or "unknown" for r in rows}),
            "tokens": {k: sum(r[k] or 0 for r in rows) for k in ("hit", "miss", "output")},
        }


@contextmanager
def audit_window():
    """对账跨越网络请求。只允许本次独立测试进程发单，崩溃后锁保留待复核。"""
    global _owner
    token = f"{os.getpid()}-{uuid4().hex}"
    with transaction() as db:
        if db.execute("SELECT 1 FROM audit_lock").fetchone():
            raise ValueError("已有对账窗口，禁止重叠")
        first = db.execute("SELECT coalesce(max(id),0) FROM calls").fetchone()[0]
        if db.execute("SELECT 1 FROM calls WHERE finished IS NULL").fetchone():
            raise ValueError("已有待核请求，先查明费用")
        db.execute("INSERT INTO audit_lock VALUES(?)", (token,))
    _owner = token
    try:
        yield first
    finally:
        _owner = None
        with transaction() as db:
            db.execute("DELETE FROM audit_lock WHERE owner=?", (token,))


@contextmanager
def audit(route):
    """仅在无其他消费时使用。仅保存差额，不保存两个余额。"""
    with audit_window() as first, measure(route, first) as report:
        yield report


@contextmanager
def measure(route, first):
    before = balance(route)
    if before <= 0:
        raise ValueError("无法开始付费对照")
    report = {}
    try:
        yield report
    finally:
        with transaction() as db:
            last = db.execute("SELECT coalesce(max(id),0) FROM calls").fetchone()[0]
        for delay in (1, 4, 12, 25):
            sleep(delay)
            after = balance(route)
            resolution = max(before.as_tuple().exponent, after.as_tuple().exponent)
            delta = int((before - after) * 10**9)
            report.update(mark(first, delta, max(1, 10 ** (9 + resolution)), last))
            if not report["requests"] or report["status"] == "match" or delta > report["expected_nano"]:
                break
        print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    with transaction() as db:
        print(totals(db, now().date().isoformat()))
        for row in db.execute("""SELECT id, started, model, actual, hit, miss, output, held,
                                 expected_nano, observed_nano, audit FROM calls ORDER BY id DESC LIMIT 10"""):
            print(dict(row))
