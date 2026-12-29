"""自动巡检。公开目录只做线索，账号实际列出、受控试题通过后才加入路由。"""

import argparse
import json
import re
import subprocess
import sys
import uuid
from datetime import timedelta

import billing
import catalog
import duo
import gateway
import quota
import strategy
import timeline
import trials
import watch

SOURCES = ("qwenwork", "trae-cn", "doubao-cli")
FAILURES = (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError)
PAUSE = catalog.ROOT / "pause-discovery"
LIMIT = 2


def inventory():
    found = {}
    try:
        gateway.verify()
        raw = gateway.command("models")
        for source in SOURCES[:2]:
            ids = re.findall(r"(?m)^\s*(" + source + r"/[a-zA-Z0-9_.-]{1,80})(?=\s|$)", raw)
            if ids:
                found[source] = sorted(set(ids))
    except FAILURES:
        pass
    try:
        result = subprocess.run(
            [str(quota.binary("doubao-cli")), "model", "list"],
            capture_output=True,
            check=True,
            timeout=65,
            stdin=subprocess.DEVNULL,
            creationflags=gateway.FLAGS,
        )
        ids = re.findall(r"(?m)^([a-zA-Z0-9][a-zA-Z0-9_.-]{0,79})\s+", result.stdout.decode("utf8"))
        if ids:
            found["doubao-cli"] = ["doubao-cli/" + x for x in ids if x != "9"]
    except FAILURES:
        pass
    return found


def update(old, found, now):
    previous = old.get("inventory", {})
    new = []
    for source, items in found.items():
        if source in previous:
            new.extend(sorted(set(items) - set(previous[source])))
    merged = {**previous, **found}
    listed = {m for items in merged.values() for m in items}
    active = [m for m in old.get("active", []) if m in listed and catalog.eligible(m)]
    return dict(
        old,
        at=now.isoformat(),
        inventory=merged,
        new=new,
        missing=[s for s in SOURCES if s not in found],
        active=active,
        queue=list(dict.fromkeys([*new, *old.get("queue", []), *sorted(listed)])),
    )


def headlines(k):
    terms = catalog.read(catalog.ROOT / (k + ".json")).get("rows", {}).get("terms", "")
    return list(
        dict.fromkeys(
            re.findall(r"[\w.-]{2,16}(?:限时免费|灵感赛|折扣活动|免费畅用|积分活动|限时优惠)", terms)
        )
    )[:5]


def changes():
    report = catalog.read(catalog.ROOT / "latest.json")
    sources = report.get("sources", {})
    changes = {k: v.get("changes", 0) for k, v in sources.items() if v.get("changes")}
    return {
        "at": report.get("utc"),
        "total": len(sources),
        "changes": changes,
        "failed": [k for k, v in sources.items() if v.get("error")],
        "offers": [
            {
                "key": k,
                "url": url,
                "changed": k in changes,
                "headlines": headlines(k),
                "ok": bool(sources.get(k, {}).get("last_good")) and not sources.get(k, {}).get("error"),
            }
            for k, (url, _) in watch.OFFERS.items()
        ],
    }


def known():
    routes = {name: via for via, name in gateway.SUBS.items() if not via.startswith("new-")}
    routes.update(
        {
            "doubao-cli/" + r["model"]: via
            for via, r in duo.CONFIG["routes"].items()
            if r["harness"] == "doubao-cli" and not via.startswith("new-")
        }
    )
    return routes


def choose(state, found, now):
    history = state.get("tested", {})
    existing = known()
    blocked = strategy.disabled()
    offers = state.get("public", {}).get("changes", {})

    def activity(model):
        source = model.split("/")[0]
        prefix = {"qwenwork": "offer_qwen", "trae-cn": "offer_trae"}.get(source)
        return bool(prefix and any(k.startswith(prefix) for k in offers))

    def priority(model):
        return (
            model not in state["new"],
            not activity(model),
            model in history,
            state.get("blocked", {}).get(model, ""),
            history.get(model, ""),
            model in existing,
        )

    for m in sorted(state["queue"], key=priority):
        if m not in found.get(m.split("/")[0], []):
            continue
        if m not in existing and not catalog.eligible(m):
            continue
        if existing.get(m, catalog.alias(m)) in blocked:
            continue
        cooldown = 3 if activity(m) or m in state["new"] else 21
        if history.get(m, "") >= (now - timedelta(days=cooldown)).isoformat():
            continue
        if len(state["active"]) >= 32 and m not in existing and m not in state["active"]:
            continue
        yield m


def reserve(day):
    with billing.transaction() as db:
        db.execute("CREATE TABLE IF NOT EXISTS probe_count(day TEXT PRIMARY KEY, count INTEGER)")
        db.execute("INSERT OR IGNORE INTO probe_count VALUES(?,0)", (day,))
        return bool(
            db.execute(
                "UPDATE probe_count SET count=count+2 WHERE day=? AND count+2<=?", (day, LIMIT)
            ).rowcount
        )


def probe(model, job, now, roles):
    via = known().get(model) or catalog.register(model, duo.CONFIG, gateway, quota)
    if via in gateway.SUBS:
        if gateway.health() == "offline":
            gateway.start()
        if model not in gateway.list_models():
            return []
    if not reserve(now.date().isoformat()):
        return []
    results = []
    for role in roles:
        if PAUSE.exists():
            break
        timeline.emit("scan", job, "合成测评", model + " · " + role)
        row = trials.sample(via, role, "guided")
        trials.ROOT.mkdir(parents=True, exist_ok=True)
        watch.save(trials.ROOT / (uuid.uuid4().hex + ".json"), row)
        ok = bool(row["ok"] and row["score"] == 1)
        results.append(
            {
                "role": role,
                "ok": ok,
                "seconds": row["seconds"],
                "cost": row["cost"],
                "unit": row["unit"],
                "reason": "通过" if ok else ("调用失败" if not row["ok"] else "未达标"),
            }
        )
        if not ok or (row["cost"] or 0) > (0.1 if row["unit"] == "%" else 1):
            break
    return results


def run(job, public=True, testing=True):
    now = billing.now()
    catalog.ROOT.mkdir(parents=True, exist_ok=True)
    if PAUSE.exists():
        return
    if public:
        timeline.emit("scan", job, "公开巡检", "模型、活动、价目与插件")
        subprocess.run(
            [sys.executable, "-I", "-X", "utf8", watch.__file__],
            timeout=540,
            check=True,
            stdout=subprocess.DEVNULL,
            creationflags=gateway.FLAGS,
        )
    found = inventory()
    state = update(catalog.read(), found, now)
    state["public"] = changes()
    state["queue"] = [m for m in state["queue"] if any(m in v for v in state["inventory"].values())]
    watch.save(catalog.STATE, state)
    timeline.emit(
        "scan",
        job,
        "目录核对",
        f"账号可见 {sum(map(len, found.values()))} 项 · 新增 {len(state['new'])} 项 · 公开变化 {len(state['public']['changes'])} 个来源",
    )
    if testing and not PAUSE.exists():
        for model in choose(state, found, now):
            try:
                cycle = (
                    state.get("cycle", {}).get(model, 0)
                    if model in known() or model in state["active"]
                    else 0
                )
                roles = (("extract", "code"), ("test", "review"), ("reason", "write"))[cycle % 3]
                results = probe(model, job, now, roles)
            except FAILURES as exc:
                timeline.emit("scan", job, "测试受阻", model + " · " + type(exc).__name__)
                results = []
            if not results:
                state.setdefault("blocked", {})[model] = now.isoformat()
                state["queue"].remove(model)
                state["queue"].append(model)
                watch.save(catalog.STATE, state)
            if results:
                state.setdefault("cycle", {})[model] = cycle + 1
                state.setdefault("tested", {})[model] = now.isoformat()
                passed = len(results) == 2 and all(r["ok"] for r in results)
                if model in state["active"]:
                    state["active"].remove(model)
                if passed and model not in known():
                    state["active"].insert(0, model)
                state["last"] = {
                    "model": model,
                    "at": now.isoformat(),
                    "passed": passed,
                    "results": results,
                }
                state["queue"].remove(model)
                state["queue"].append(model)
                watch.save(catalog.STATE, state)
                timeline.emit("scan", job, "通过并参选" if passed else "保留候选", model)
            break
    timeline.emit(
        "scan",
        job,
        "巡检结束",
        f"已接入 {len(state['active'])} 个新增组合 · 目录缺失 {len(state['missing'])} 家",
    )
    print(
        json.dumps(
            {
                "new": state["new"],
                "active": state["active"],
                "missing": state["missing"],
                "last": state.get("last"),
            },
            ensure_ascii=False,
        )
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--skip-public", action="store_true")
    p.add_argument("--observe", action="store_true")
    args = p.parse_args()
    job = uuid.uuid4().hex[:12]
    with billing.transaction() as db:
        db.execute("CREATE TABLE IF NOT EXISTS scan_lock(id INTEGER PRIMARY KEY, job TEXT, until TEXT)")
        db.execute("DELETE FROM scan_lock WHERE until<?", (billing.now().isoformat(),))
        if not db.execute(
            "INSERT OR IGNORE INTO scan_lock VALUES(1,?,?)",
            (job, (billing.now() + timedelta(minutes=35)).isoformat()),
        ).rowcount:
            return
    try:
        run(job, not args.skip_public, not args.observe)
    except FAILURES as exc:
        timeline.emit("scan", job, "巡检异常", type(exc).__name__)
        raise
    finally:
        with billing.transaction() as db:
            db.execute("DELETE FROM scan_lock WHERE job=?", (job,))


if __name__ == "__main__":
    main()
