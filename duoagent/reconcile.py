"""只读核对脱敏的供应商用量汇总，按同一批用量回算候选渠道标价。"""

import argparse
import json
from decimal import Decimal
from pathlib import Path

from billing import transaction

# 2026-12-26 社团站充值展示价，空闲时段，按命中、未命中、输出排序。
CLUB = {
    "deepseek-flash": ("0.010163", "0.50813", "2.0325"),
    "deepseek-v4-pro": ("0.07622", "2.2866", "6.8598"),
}


def quote(row, prices):
    return sum(Decimal(p) * row[k] for k, p in zip(("hit", "miss", "output"), prices, strict=True)) / 10**6


def summary(first, last):
    if not 1 <= first <= last:
        raise ValueError("编号范围无效")
    with transaction() as db:
        rows = db.execute(
            """SELECT actual, count(*) requests, sum(hit) hit, sum(miss) miss,
                      sum(output) output, sum(expected_nano) expected
               FROM calls WHERE id BETWEEN ? AND ? AND finished IS NOT NULL GROUP BY actual""",
            (first, last),
        ).fetchall()
    if sum(r["requests"] for r in rows) != last - first + 1 or any(not r["actual"] for r in rows):
        raise ValueError("记录缺失、待核或缺少模型名")
    return {r["actual"]: {k: r[k] for k in ("requests", "hit", "miss", "output", "expected")} for r in rows}


def compare(local, bill):
    if set(local) != set(bill):
        raise ValueError("账单与本地模型不一致")
    result = {}
    for model, row in local.items():
        other = bill[model]
        keys = ("requests", "hit", "miss", "output")
        if not all(type(other[k]) is int and row[k] == other[k] for k in keys):
            raise ValueError("请求数或用量不符，无法归因")
        if not isinstance(other["cny"], str):
            raise TypeError("金额请用十进制字符串")
        paid = Decimal(other["cny"])
        if not paid.is_finite() or paid < 0:
            raise ValueError("金额无效")
        result[model] = str(paid - Decimal(row["expected"]) / 10**9)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=int)
    parser.add_argument("last", type=int)
    parser.add_argument("--bill", type=Path)
    args = parser.parse_args()
    local = summary(args.first, args.last)
    for model, row in local.items():
        print(model, row, "预估元", Decimal(row["expected"]) / 10**9)
        if model in CLUB:
            print("社团站空闲价假设（同用量和缓存，未核实）", quote(row, CLUB[model]))
    if args.bill:
        print("账单减预估（元）", compare(local, json.loads(args.bill.read_text(encoding="utf-8-sig"))))
