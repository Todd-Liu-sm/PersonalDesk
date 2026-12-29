"""只根据本机已核对的同题记录，在本单允许的组合中选择。"""

from fractions import Fraction

from providers import CONFIG


def validate(ok, message):
    if not ok:
        raise ValueError(message)


def select(policy, role, allowed):
    default = CONFIG["roles"][role]
    validate(default in allowed, "对照基准未授权")
    candidates = policy["routes"]
    floor = policy["minimum_pass_percent"]
    validate(type(floor) is int and 0 < floor <= 100 and default in candidates, "质量标准或基准缺失")
    validate(policy["role"] == role and policy["currency"] == "CNY", "角色或计价单位不匹配")
    validate(policy["local"] is True and policy["mock"] is False, "只接受本机真实评测")
    results = {}
    for via, entry in candidates.items():
        if via not in allowed:
            continue
        target = CONFIG["routes"][via]
        validate(
            entry["model"] == target["model"]
            and entry["base"] == target["base"]
            and entry["harness"] == target["harness"],
            "路线与评测不一致",
        )
        validate(
            all(
                isinstance(entry[k], str) and entry[k].strip()
                for k in ("model_version", "harness_version", "effort")
            ),
            "评测版本或推理档缺失",
        )
        costs = {}
        for trial in entry["trials"]:
            case = trial["case"]
            validate(isinstance(case, str) and case and case not in costs, "重复或缺失题号")
            validate(type(trial["accepted"]) is bool, "需要最终验收结果")
            parts = [trial[k] for k in ("dispatch", "execution", "review", "rework")]
            validate(all(type(v) is int and v >= 0 for v in parts), "费用缺失或无效")
            costs[case] = sum(parts)
        passed = sum(t["accepted"] for t in entry["trials"])
        validate(len(costs) >= 2, "至少需要两道不同的本机对照题")
        results[via] = {
            "cases": sorted(costs),
            "passed": passed,
            "total_micro_cny": sum(costs.values()),
            "qualified": 100 * passed >= floor * len(costs),
        }
    baseline = results[default]
    validate(all(v["cases"] == baseline["cases"] for v in results.values()), "对照题集不一致")
    eligible = [via for via, v in results.items() if v["qualified"]]
    validate(eligible, "授权组合均未达质量线")

    def order(via):
        v = results[via]
        return Fraction(v["total_micro_cny"], v["passed"]), via != default, -v["passed"], via

    winner = min(eligible, key=order)
    if winner != default:
        validate(
            baseline["passed"] > 0 and order(winner)[0] < order(default)[0],
            "基准没有成功样本或候选没有降低交付成本，不能自动切换",
        )
    return winner, {
        "default": default,
        "selected": winner,
        "minimum_pass_percent": floor,
        "comparison": results,
    }
