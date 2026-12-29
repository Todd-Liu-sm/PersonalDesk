"""按任务类型、同题结果和最近反馈选择执行者，不让外部模型更改授权。"""

import json
import os
import statistics
from datetime import datetime

import billing
import catalog
import gateway
import quota
import skills_local
import timeline
import zhipu
from providers import CONFIG

TRIALS = gateway.ROOT / "artifacts/duoagent/trials"
ROUTES = CONFIG["routes"]


def observations(db):
    db.execute("""CREATE TABLE IF NOT EXISTS outcomes(
        id INTEGER PRIMARY KEY, at TEXT NOT NULL, via TEXT, role TEXT, variant TEXT, model TEXT,
        harness TEXT, seconds REAL, ok INTEGER, score INTEGER, cost REAL, unit TEXT)""")


def log(via, role, variant, seconds, ok, cost=None, unit=None):
    route = ROUTES[via]
    with billing.transaction() as db:
        observations(db)
        return db.execute(
            """INSERT INTO outcomes
            (at,via,role,variant,model,harness,seconds,ok,cost,unit) VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (
                billing.now().isoformat(),
                via,
                role,
                variant,
                route["model"],
                route["harness"],
                round(seconds, 3),
                int(ok),
                cost,
                unit,
            ),
        ).lastrowid


def judge(ticket, accepted):
    with billing.transaction() as db:
        observations(db)
        cur = db.execute("UPDATE outcomes SET score=? WHERE id=? AND ok=1", (int(accepted), ticket))
        if not cur.rowcount:
            raise ValueError("记录不存在或没有返回可验收的结果")
        job = db.execute("SELECT name FROM sqlite_master WHERE name='timeline'").fetchone()
        link = (
            db.execute(
                "SELECT job FROM timeline WHERE source='auto' AND detail LIKE ? ORDER BY id DESC LIMIT 1",
                (f"#{int(ticket)} · %",),
            ).fetchone()
            if job
            else None
        )
    timeline.emit(
        "auto",
        link[0] if link else f"ticket-{ticket}",
        "验收通过" if accepted else "已退回",
        f"#{ticket}",
    )


def records():
    rows = []
    for file in TRIALS.glob("*.json"):
        try:
            row = json.loads(file.read_bytes())
            if row.get("via") in ROUTES:
                rows.append(row)
        except OSError, ValueError, AttributeError:
            continue
    with billing.transaction() as db:
        observations(db)
        rows.extend(dict(r) for r in db.execute("SELECT * FROM outcomes ORDER BY id DESC LIMIT 400"))
    return rows


def pack_status():
    try:
        cfg = zhipu.read()
        with billing.transaction() as db:
            remaining = zhipu.available(db, cfg, billing.now())
            used = db.execute(
                """SELECT coalesce(sum(held),0) FROM calls
                WHERE service=? AND (finished IS NULL OR finished>=?)""",
                (zhipu.BASE, billing.now().date().isoformat()),
            ).fetchone()[0]
        return {
            "remaining": remaining,
            "expiry": cfg.get("expiry", ""),
            "risk": used,
            "configured": bool(cfg.get("protected") or os.getenv("ZHIPU_API_KEY")),
        }
    except ValueError, OSError, TypeError:
        return {"remaining": 0, "expiry": "", "risk": 0, "configured": False}


def preferences(db):
    db.execute("CREATE TABLE IF NOT EXISTS disabled(via TEXT PRIMARY KEY)")


def disabled():
    with billing.transaction() as db:
        preferences(db)
        return {r[0] for r in db.execute("SELECT via FROM disabled")}


def options(snapshot, pack):
    active = set(catalog.read().get("active", []))
    for via, route in ROUTES.items():
        if via.startswith("new-") and not any(catalog.alias(m) == via for m in active):
            continue
        kind = quota.kind(route)
        if via in gateway.SUBS:
            provider = route["model"].split("/")[0]
            account = snapshot["accounts"].get(provider, {})
            if route["model"] in snapshot["models"] and account.get("value", 0) > 0:
                yield via, account["value"]
        elif route["harness"] == "doubao-cli" and quota.binary("doubao-cli").exists():
            yield via, None
        elif (
            kind == "pack"
            and pack["configured"]
            and pack["remaining"] >= 3000
            and pack["risk"] < zhipu.MAX_RISK
        ):
            yield via, pack["remaining"]
        elif kind == "glm-free" and pack["configured"]:
            yield via, None


def recent(via, rows, now):
    route = ROUTES[via]
    history = []
    for r in rows:
        if (r.get("via"), r.get("model"), r.get("harness")) != (via, route["model"], route["harness"]):
            continue
        try:
            age = now - datetime.fromisoformat(r["at"]).timestamp()
        except TypeError, ValueError, KeyError:
            continue
        if 0 <= age < 30 * 86400:
            history.append(r)
    return sorted(history, key=lambda r: r["at"], reverse=True)


def rank(role, snapshot, rows, pack, night, allowed=None, guided=True):
    """硬限制优先。仅用同角色同配置的证据。积分只比较占该来源余额的比例。"""
    now = billing.now().timestamp()
    pool = []
    ready = dict(options(snapshot, pack))
    if night and role in ("write", "extract"):
        ready["qwen"] = None
    fallback = {}
    blocked = disabled()
    for via, balance in ready.items():
        if via in blocked:
            continue
        if allowed is not None and via not in allowed:
            continue
        route = ROUTES[via]
        history = recent(via, rows, now)
        if (
            history
            and not history[0]["ok"]
            and now - datetime.fromisoformat(history[0]["at"]).timestamp() < 900
        ):
            continue
        if not any(r["role"] == role and r["ok"] and r.get("score") == 0 for r in history):
            fallback[via] = {
                "via": via,
                "variant": "guided" if guided else "base",
                "skill": skills_local.SKILLS[role][0] if guided else "基础角色",
                "reason": "夜间免费时段" if via == "qwen" else "可用的基础组合，尚无合格同题对照",
                "samples": 0,
            }
        for variant in ("guided", "base") if guided else ("base",):
            same = [r for r in history if r["role"] == role and r["variant"] == variant][:12]
            grades = [r["score"] for r in same if r["ok"] and r.get("score") is not None]
            if not grades or not grades[0] or sum(grades) / len(grades) < 0.75:
                continue
            times = [r["seconds"] for r in same if r["ok"]]
            latency = statistics.median(times)
            quality = (sum(grades) + 1) / (len(grades) + 2)
            reliability = (sum(bool(r["ok"]) for r in history[:12]) + 2) / (len(history[:12]) + 2)
            costs = [r["cost"] for r in same if r.get("cost") is not None]
            if quota.kind(route) == "pack":
                costs = [
                    sum(r["usage"].get(k, 0) for k in ("prompt_tokens", "completion_tokens"))
                    for r in same
                    if r.get("usage")
                ] + costs
            cost = statistics.median(costs) if costs else None
            penalty = 0 if quota.kind(route) == "glm-free" else 3
            if cost and balance:
                penalty = min(22, 100000 * cost / balance)
            value = 65 * quality + 15 * reliability + 20 / (1 + latency / 12) - penalty
            signal = (
                "消耗未知"
                if not cost
                else f"观测消耗 {cost:g} "
                + (
                    "token"
                    if quota.kind(route) == "pack"
                    else "百分点"
                    if via.startswith("trae")
                    else "积分"
                )
            )
            if quota.kind(route) == "glm-free":
                signal = "官方免费"
            pool.append(
                {
                    "via": via,
                    "variant": variant,
                    "score": round(value, 3),
                    "skill": skills_local.SKILLS[role][0] if variant == "guided" else "基础角色",
                    "samples": len(grades),
                    "reason": f"验收 {sum(grades)}/{len(grades)} · 中位 {latency:.1f} 秒 · {signal}",
                }
            )
    if "qwen" in fallback:
        return max(
            (r for r in pool if r["via"] == "qwen"), key=lambda r: r["score"], default=fallback["qwen"]
        )
    if pool:
        return max(pool, key=lambda row: row["score"])
    # 缺同题依据时只使用已验证的基础组合，故障后不重放原请求。
    # 夜间免费路线如可用，已在上方返回。故障时按该角色常规次序处理。
    default = gateway.choose(role, False, snapshot)
    for via in dict.fromkeys([default, "doubao-cli", "qwenwork", "trae-cn"]):
        if via in fallback:
            return fallback[via]
    raise ValueError("没有符合时段、质量和额度的组合，未调用现金 API")


def select(role, allowed=None, snapshot=None, guided=True):
    return rank(
        role,
        snapshot if snapshot is not None else gateway.status(),
        records(),
        pack_status(),
        quota.night() and ROUTES["qwen"]["base"] != "https://example.invalid/v1",
        allowed,
        guided,
    )
