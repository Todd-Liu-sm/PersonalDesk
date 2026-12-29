"""固定合成题。每个模型按角色评测，原始回答只保留在本机研究目录。"""

import argparse
import ast
import json
import operator
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

import billing
import duo
import gateway
import quota
import skills_local

CASES = {
    "write": "写一条给学生的公告。包含“周三”“图书馆”“14:00”“带学生证”。不出现“免费”和感叹号。总共不超过34个字符。只返回公告。",
    "extract": "原文：7月3日 A报12箱，B未报。7月4日更正A为9箱，C明确报0箱。只返回JSON对象，键A、B、C，值为最新箱数整数，未报用null。",
    "code": "只返回一个Python布尔表达式，变量h为0到23的整数，m为0到59的整数。判断是否落在当天23:30含至次日06:15不含的跨午夜时段。只允许变量、整数、括号、+、-、*、and、or、not、比较符。不要代码围栏。",
    "test": "整数n合法区间为-2<=n<4。只返回JSON数组，按升序列出紧挨两端的四个边界数据，每个元素为[n,合法性布尔值]，每端各有一个合法一个非法。",
    "review": "审查 Python 函数 def valid(x): return 0 < x <= 8 。需求为整数0到7（两端都含）。首行PASS或FAIL，次行只返回所有误判整数的升序JSON数组。",
    "reason": "仓库每箱占3格、每桶占5格。共41格必须放满，箱桶均为正整数，箱数不超过9。只返回JSON数组，按箱数升序列出全部可行[箱数,桶数]。",
}
ROOT = gateway.ROOT / "artifacts" / "duoagent" / "trials"
OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
}


def expr(node, h, m):
    if isinstance(node, ast.Name):
        return {"h": h, "m": m}[node.id]
    if isinstance(node, ast.Constant) and type(node.value) is int and abs(node.value) < 10000:
        return node.value
    if isinstance(node, ast.BoolOp):
        vals = [expr(x, h, m) for x in node.values]
        return all(vals) if isinstance(node.op, ast.And) else any(vals)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return not expr(node.operand, h, m)
    if isinstance(node, ast.BinOp) and type(node.op) in (ast.Add, ast.Sub, ast.Mult):
        return OPS[type(node.op)](expr(node.left, h, m), expr(node.right, h, m))
    if isinstance(node, ast.Compare):
        vals = [expr(x, h, m) for x in [node.left, *node.comparators]]
        return all(OPS[type(k)](vals[i], vals[i + 1]) for i, k in enumerate(node.ops))
    raise ValueError("表达式超出允许范围")


def score(role, text):
    try:
        text = text.strip()
        if role == "code":
            tree = ast.parse(text, mode="eval").body
            if len(list(ast.walk(tree))) > 100:
                return 0
            return int(all(expr(tree, t // 60, t % 60) is (t >= 1410 or t < 375) for t in range(1440)))
        if role == "write":
            return int(
                len(text) <= 34
                and all(x in text for x in ["周三", "图书馆", "14:00", "带学生证"])
                and not re.search("[!！]|免费", text)
            )
        if role == "review":
            if not text.startswith("FAIL\n"):
                return 0
            text = text[5:]
        expected = {
            "extract": {"A": 9, "B": None, "C": 0},
            "test": [[-3, False], [-2, True], [3, True], [4, False]],
            "review": [0, 8],
            "reason": [[2, 7], [7, 4]],
        }
        return int(
            json.dumps(json.loads(text), sort_keys=True) == json.dumps(expected[role], sort_keys=True)
        )
    except TypeError, KeyError, ValueError, SyntaxError, RecursionError:
        return 0


def balances():
    try:
        return gateway.account_status(json.loads(gateway.command("accounts", "--json")))
    except TypeError, ValueError, AttributeError, OSError, subprocess.SubprocessError:
        return {}


def sample(via, role, variant):
    route = duo.CONFIG["routes"][via]
    kind = quota.kind(route)
    if kind == "cash" or route["harness"] == "trae-cli":
        raise ValueError("不允许现金或未验证客户端")
    provider = route["model"].split("/")[0] if route["harness"] == "magpie" else None
    before = balances().get(provider) if provider else None
    if provider and not (before and before["value"] > 0):
        raise ValueError("额度未知或已用完")
    task = CASES[role]
    if variant == "guided":
        task = skills_local.guide(role, variant) + "\n" + task
    tasks = duo.plan({"tasks": [{"id": "test", "role": role, "task": task, "via": via, "limit": 768}]})
    start = time.monotonic()
    try:
        row = duo.execute(tasks, [via], 1, 768, 1)["results"]["test"]
    except (OSError, ValueError, RuntimeError) as e:
        row = {"status": "error", "error": type(e).__name__}
    duration = round(time.monotonic() - start, 3)
    after = balances().get(provider) if provider else None
    cost = None
    if before and after and before["unit"] == after["unit"] and before["value"] > after["value"]:
        cost = round(before["value"] - after["value"], 5)
    raw = row.get("output", "")
    return {
        "via": via,
        "role": role,
        "model": route["model"],
        "harness": route["harness"],
        "variant": variant,
        "at": billing.now().isoformat(),
        "seconds": duration,
        "score": score(role, raw),
        "ok": row["status"] in ("ok", "rejected"),
        "cost": cost,
        "unit": before["unit"] if before else None,
        "before": before,
        "after": after,
        "error": row.get("error"),
        "output": raw,
        "usage": row.get("usage", {}),
    }


def batch(via, roles, variant):
    for role in roles:
        try:
            row = sample(via, role, variant)
        except ValueError as exc:
            print(via, role, str(exc), flush=True)
            break
        ROOT.mkdir(parents=True, exist_ok=True)
        file = ROOT / (billing.now().strftime("%Y%m%d-%H%M%S-%f") + f"-{via}-{role}.json")
        file.write_text(json.dumps(row, ensure_ascii=False, indent=2), encoding="utf-8")
        print(via, role, variant, row["score"], row["seconds"], row["cost"], row["error"], flush=True)
        if not row["ok"] or (row["cost"] or 0) > (1 if row["unit"] == "%" else 15):
            break


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--via", nargs="+", required=True, choices=list(duo.CONFIG["routes"]))
    p.add_argument("--roles", nargs="+", choices=list(CASES), default=list(CASES))
    p.add_argument("--variant", choices=["base", "guided"], default="guided")
    args = p.parse_args()
    sources = [
        duo.CONFIG["routes"][v]["model"].split("/")[0]
        if v in gateway.SUBS
        else duo.CONFIG["routes"][v]["base"]
        for v in args.via
    ]
    if len(sources) != len(set(sources)):
        p.error("同一账号一次只测一个组合")
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [
            pool.submit(batch, v, args.roles[i:] + args.roles[:i], args.variant)
            for i, v in enumerate(args.via)
        ]
        for future in futures:
            future.result()
