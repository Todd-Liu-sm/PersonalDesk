"""总调度入口。仅传授权范围内的最小文本，自动选择套餐与技能，故障不重放。"""

import argparse
import json
import os
import subprocess
import sys
import time
import uuid

import desk
import desk_report
import duo
import gateway
import quota
import skills_local
import strategy
import timeline


def snapshot(fresh=False):
    if gateway.health() == "offline" and gateway.EXE.is_file():
        try:
            gateway.start()
        except OSError, ValueError, subprocess.SubprocessError:
            pass
    if gateway.health() != "locked":
        return {"models": [], "accounts": {}, "state": "离线"}
    if not fresh and (cached := gateway.quota_cache()):
        return cached
    return gateway.refresh()


def recommend(text, role, allowed, view):
    if role == "auto":
        role = desk.propose(
            {
                "text": text,
                "role": "auto",
                "via": "quota",
                "guide": False,
                "review": False,
                "limit": 1024,
            }
        )["role"]
    return {"role": role, **strategy.select(role, allowed, view)}


def dispatch(text, choice, limit, view, task=None, parent=None, host=None):
    job = uuid.uuid4().hex[:12]
    via = choice["via"]
    role = choice["role"]
    route = duo.CONFIG["routes"][via]
    kind = quota.kind(route)
    if kind == "cash" or route["harness"] == "trae-cli":
        raise ValueError("不允许按量 API 或未验证客户端")
    instruction = skills_local.guide(role, choice["variant"])
    prompt = instruction + "\n" + text if instruction else text
    tasks = duo.plan(
        {"tasks": [{"id": "work", "role": role, "via": via, "task": prompt, "limit": limit}]}
    )
    link = desk_report.start(task, parent, host, job, role, route)
    started = time.monotonic()
    timeline.emit(
        "auto", job, "匹配", f"{role} · {choice.get('skill', '')} · {choice.get('reason', '')}"
    )
    timeline.emit("auto", job, "执行", f"{route['model']} · {route['harness']}")
    try:
        result = duo.execute(tasks, [via], 1, limit, 1)["results"]["work"]
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        result = {
            "status": "error",
            "error": str(exc) if type(exc) is ValueError else type(exc).__name__,
        }
    elapsed = time.monotonic() - started
    timeline.emit("auto", job, "核对用量", f"{result['status']} · {elapsed:.2f} 秒")
    cost, unit = None, None
    if via in gateway.SUBS and view["accounts"]:
        alias = route["model"].split("/")[0]
        first = view["accounts"].get(alias, {})
        last = gateway.refresh()["accounts"].get(alias, {})
        if first and last and first["unit"] == last["unit"] and first["value"] > last["value"]:
            cost = round(first["value"] - last["value"], 6)
            unit = "百分点" if last["unit"] == "%" else "积分"
    if kind == "pack":
        usage = result.get("usage", {})
        if "prompt_tokens" in usage and "completion_tokens" in usage:
            cost = usage["prompt_tokens"] + usage["completion_tokens"]
            unit = "token"
    ticket = strategy.log(
        via, role, choice["variant"], elapsed, result["status"] in ("ok", "rejected"), cost, unit
    )
    timeline.emit(
        "auto",
        job,
        "待验收" if result["status"] in ("ok", "rejected") else "失败",
        f"#{ticket} · {via} · " + (f"{cost:g} {unit}" if cost is not None else "用量未知"),
    )
    return {
        **choice,
        **result,
        **desk_report.finish(link, result, ticket),
        "ticket": ticket,
        "seconds": round(elapsed, 2),
        "cost": cost,
        "unit": unit,
        "model": route["model"],
        "harness": route["harness"],
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["plan", "run", "status", "accept", "reject"])
    p.add_argument("ticket", type=int, nargs="?")
    p.add_argument("--role", choices=["auto", *duo.ROLES], default="auto")
    p.add_argument("--limit", type=int, default=2048)
    p.add_argument("--allow", choices=tuple(duo.CONFIG["routes"]), nargs="+")
    p.add_argument(
        "--desk-task", default=os.getenv("PERSONAL_DESK_TASK_ID"), help="关联的工作台任务 UUID"
    )
    p.add_argument("--desk-parent", default=os.getenv("PERSONAL_DESK_RUN_ID"), help="已有上级执行编号")
    p.add_argument("--desk-host", default=os.getenv("PERSONAL_DESK_HOST"), choices=desk_report.HOSTS)
    args = p.parse_args()
    if args.action in ("accept", "reject"):
        strategy.judge(args.ticket, args.action == "accept")
        accepted = args.action == "accept"
        return {
            "ticket": args.ticket,
            "accepted": accepted,
            **desk_report.judged(args.ticket, accepted),
        }
    if args.allow and not set(args.allow).intersection(gateway.SUBS):
        view = {"models": [], "accounts": {}}
    else:
        view = snapshot(fresh=args.action == "status")
    if args.action == "status":
        roles = {}
        for role in duo.ROLES:
            try:
                roles[role] = recommend("", role, args.allow, view)
            except ValueError as exc:
                roles[role] = {"error": str(exc)}
        return {"roles": roles, "accounts": view["accounts"], "pack": strategy.pack_status()}
    text = sys.stdin.buffer.read(88001).decode("utf-8-sig").strip()
    if not text or len(text) > 19000:
        raise ValueError("只接受 1 到 19000 字符的已授权任务")
    choice = recommend(text, args.role, args.allow, view)
    if args.action == "plan":
        return choice
    return dispatch(text, choice, args.limit, view, args.desk_task, args.desk_parent, args.desk_host)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        report = main()
        print(json.dumps(report, ensure_ascii=False, indent=2))
        sys.exit(2 if report.get("status") in ("error", "blocked", "rejected") else 0)
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
        print(
            json.dumps(
                {"error": str(exc) if type(exc) is ValueError else type(exc).__name__},
                ensure_ascii=False,
            )
        )
        sys.exit(2)
