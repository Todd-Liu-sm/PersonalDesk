"""读取公开评测与价格，按来源保留最近一次有效结果。"""

import csv
import html
import io
import json
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "artifacts" / "duoagent"
OFFERS = {
    "offer_trae": ("https://docs.trae.cn/ide_limited-time-discount-for-builtin-models", "使用时段说明"),
    "offer_trae_points": ("https://docs.trae.cn/ide_plans-and-billing", "积分获取"),
    "offer_qwen_standard": ("https://docs.qwenwork.cn/activity/Standard", "标准模式"),
    "offer_qwen": ("https://docs.qwenwork.cn/benefits/personal", "个人版权益"),
}
URLS = {
    "magpie_plugins": "https://raw.githubusercontent.com/magpie-community/plugins/main/registry.json",
    "magpie_trae": "https://registry.npmjs.org/@magpie-community%2Fopencode-trae-auth/latest",
    "magpie_qoder": "https://registry.npmjs.org/@magpie-community%2Fopencode-qoder-auth/latest",
    **{k: v[0] for k, v in OFFERS.items()},
    "cells": "https://huggingface.co/buckets/harness-hub/harness-leaderboard/resolve/results/cells.csv",
    "swe": "https://raw.githubusercontent.com/SWE-bench/swe-bench.github.io/master/data/leaderboards.json",
    "acp": "https://cdn.agentclientprotocol.com/registry/v1/latest/registry.json",
    "catalog": "https://models.dev/api.json",
    "or": "https://openrouter.ai/api/v1/models",
    "flash_endpoints": "https://openrouter.ai/api/v1/models/deepseek/deepseek-v4.1-flash-1214/endpoints",
    "ds": "https://api-docs.deepseek.com/zh-cn/quick_start/pricing",
    "zprice": "https://docs.bigmodel.cn/cn/guide/start/pricing.md",
    "ark": "https://docs.volcengine.com/docs/zh/ark/model-pricing.md",
}
PROJECTS = {
    "magpie": "yetone/magpie",
    "cli_proxy_api": "router-for-me/CLIProxyAPI",
    "nine_router": "decolua/9router",
    "pi": "earendil-works/pi",
    "opencode": "anomalyco/opencode",
    "dsh": "deepseek-ai/deepseek-harness",
    "acpx": "openclaw/acpx",
    "paseo": "getpaseo/paseo",
    "orca": "stablyai/orca",
    "cezar": "open-mercato/cezar",
    "loopforge": "Tencent/LoopForge",
    "ao": "OrchestratorInc/agent-orchestrator",
    "lody": "LodyAI/Lody",
    "dsh-orac": "weichuangxin420/dsh-orac",
}
for key, repo in PROJECTS.items():
    feed = "commits/HEAD" if key == "dsh-orac" else "releases"
    URLS[key] = f"https://github.com/{repo}/{feed}.atom"

SEARCH = {
    "subscription_gateways": '"subscription" "gateway" LLM',
    "orchestration": '"coding agents" orchestration',
    "routing": '"LLM" "model routing"',
    "evaluation": '"agent" "benchmark" harness',
}


def project_versions(key, raw):
    if "<!DOCTYPE" in raw or "<!ENTITY" in raw:
        raise ValueError("异常订阅格式")
    entries = ET.fromstring(raw).findall("{*}entry")
    if key == "dsh-orac":
        sha = entries[0].findtext("{*}id", "").split("/")[-1]
        if not re.fullmatch("[0-9a-f]{40}", sha):
            raise ValueError("无法核对提交")
        return {"head": sha}
    prefix = f"https://github.com/{PROJECTS[key]}/releases/tag/"
    tags = [link.get("href", "")[len(prefix):] for entry in entries
            for link in entry.findall("{*}link") if link.get("href", "").startswith(prefix)]
    if not tags:
        raise ValueError("缺少发布记录")
    plain = next((t for t in tags if re.fullmatch(r"(?:desktop-|dsh-)?v?\d+\.\d+\.\d+", t)), None)
    return {"feed_first": tags[0], "plain_tag_in_feed": plain}


def parse(key, raw):
    if key == "magpie_plugins":
        return {p["package"]: sorted(p["providers"]) for p in json.loads(raw)["plugins"]
                if p.get("providers") and isinstance(p["providers"], list)}
    if key in ("magpie_qoder", "magpie_trae"):
        pkg = json.loads(raw)
        if pkg["name"] != "@magpie-community/opencode-" + key.split("_")[1] + "-auth":
            raise ValueError("插件名称不匹配")
        return {"version": pkg["version"], "integrity": pkg["dist"]["integrity"]}
    if key in OFFERS:
        # 页面脚本、样式和随机标识不参与对比。活动结束、下架也需要人工复核。
        page = re.sub(r"(?is)<(script|style|svg)\b[^>]*>.*?</\1>", " ", raw)
        text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", page)).split())
        if OFFERS[key][1] not in text or len(text) < 140 or "积分" not in text:
            raise ValueError("缺少活动正文")
        return {"terms": text[:32000]}
    if key in PROJECTS:
        return project_versions(key, raw)
    if key in SEARCH:
        data = json.loads(raw)
        if data.get("incomplete_results", True):
            raise ValueError("搜索不完整")
        return {r["full_name"].lower(): r["full_name"] for r in data["items"]
                if not r["archived"] and not r["fork"]
                and re.fullmatch(r"[\w.-]+/[\w.-]+", r["full_name"])}
    if key == "ark":
        block = raw.split("### 在线推理（常规）", 1)[1].split("#### 补充说明", 1)[0]
        if "元/M token" not in block or "Doubao" not in block:
            raise ValueError("方舟价格页变化")
        rows = {}
        name = ""
        for line in block.splitlines():
            if not line.startswith("|") or line.startswith("|---"):
                continue
            cells = [" ".join(x.split()) for x in line.replace("<br>", " ").replace("\\-", "-").split("|")[1:-1]]
            if cells:
                name = cells[0] or name
                rows.setdefault(name, []).append(cells[1:])
        if not any(n.startswith("Doubao") for n in rows):
            raise ValueError("缺少豆包价格")
        return rows
    if key == "cells":
        return {r["path"]: r for r in csv.DictReader(io.StringIO(raw)) if r["rate"]}
    if key == "ds":
        text = " ".join(html.unescape(re.sub("<[^>]+>", " ", raw)).split())
        if "百万tokens" not in text or "deepseek" not in text.lower():
            raise ValueError("价格页变化")
        return {
            "price": text[max(0, text.index("百万tokens") - 450) :].split("Search 与 Fetch API 价格")[0]
        }
    if key == "zprice":
        rows = {}
        name = ""
        for line in raw.splitlines():
            row = line.lstrip("> ").strip()
            if not row.startswith("|"):
                name = ""
                continue
            first = row.split("|")[1].strip()
            if first:
                name = first if re.match(r"^(?:GLM|glm|Cog|Embd|Embedding)", first) else ""
            if name:
                rows[name] = rows[name] + "\n" + row if name in rows else row
        return rows
    data = json.loads(raw)
    if key == "flash_endpoints":
        if data["data"]["id"] != "deepseek/deepseek-v4.1-flash-1214":
            raise ValueError("模型版本已变更")
        rows = {}
        for endpoint in data["data"]["endpoints"]:
            price = endpoint["pricing"]
            if not {"prompt", "completion"} <= price.keys():
                raise ValueError("端点价格不完整")
            tag = endpoint["tag"] + "/" + str(endpoint.get("service_tier"))
            if tag in rows:
                raise ValueError("端点标识重复")
            rows[tag] = {k: endpoint.get(k) for k in (
                "provider_name", "pricing", "quantization", "context_length", "supports_tool_choice",
            )}
        return rows
    if key == "catalog":
        return {
            p + "/" + m: {k: x.get(k) for k in ("cost", "tool_call", "limit", "status")}
            for p, v in data.items()
            for m, x in v["models"].items()
        }
    if key == "acp":
        return {a["id"]: [a["name"], a["version"], a.get("repository")] for a in data["agents"]}
    if key == "swe":
        return {
            b["name"] + "/" + r["folder"]: {
                k: r.get(k)
                for k in (
                    "name",
                    "agent",
                    "model_display",
                    "resolved",
                    "date",
                    "instance_cost",
                    "warning",
                    "checked",
                )
            }
            for b in data["leaderboards"]
            for r in b["results"]
        }
    if data.get("links", {}).get("next"):
        raise ValueError("目录分页，需要核对")
    return {m["id"]: m["pricing"] for m in data["data"]}


def fetch(key):
    try:
        req = urllib.request.Request(URLS[key], headers={"User-Agent": "DuoAgent-monitor/1.0"})
        with urllib.request.urlopen(req, timeout=24) as resp:
            raw = resp.read(32000000).decode("utf-8")
        rows = parse(key, raw)
        if not rows:
            raise ValueError("空数据")
        return rows, None
    except (OSError, ValueError, TypeError, AttributeError, KeyError, IndexError, csv.Error, ET.ParseError) as exc:
        if hasattr(exc, "code"):
            return None, f"HTTP {exc.code}"
        return None, type(exc).__name__


def diff(old, new):
    if old and len(new) < 0.7 * len(old):
        raise ValueError("条目骤减，保留旧数据")
    return {
        k: {"before": old.get(k), "after": new.get(k)}
        for k in sorted(old.keys() | new.keys())
        if old.get(k) != new.get(k)
    }


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def main():
    ROOT.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC)
    # 北京时间每周一刷新三个方向。首次建基线，失败次日补查。
    local = now + timedelta(hours=8)
    start = (local - timedelta(days=local.weekday())).date()
    for key, query in SEARCH.items():
        file = ROOT / (key + ".json")
        if file.exists():
            last = datetime.fromisoformat(json.loads(file.read_bytes())["utc"])
            if (last + timedelta(hours=8)).date() >= start:
                continue
        terms = urllib.parse.quote(query + " archived:false fork:false stars:>=10")
        URLS[key] = f"https://api.github.com/search/repositories?q={terms}&sort=updated&per_page=50"
    stamp = now.isoformat()
    report = {"utc": stamp, "sources": {}}
    changes = {}
    with ThreadPoolExecutor(max_workers=5) as pool:
        for k, (rows, error) in zip(URLS, pool.map(fetch, URLS)):
            file = ROOT / (k + ".json")
            previous = json.loads(file.read_bytes()) if file.exists() else {}
            item = {"url": URLS[k], "last_good": previous.get("utc")}
            report["sources"][k] = item
            if not error:
                if k in SEARCH:
                    # 搜索结果是滑动窗口，未出现不代表下架。
                    rows = {**previous.get("rows", {}), **rows}
                try:
                    delta = diff(previous.get("rows", rows), rows)
                except ValueError as exc:
                    error = str(exc)
            if error:
                item["error"] = error
                continue
            item.update(count=len(rows), last_good=stamp, changes=len(delta), baseline=not previous)
            if delta:
                changes[k] = delta
            if k == "or":
                report["free_listings"] = [
                    m
                    for m, p in rows.items()
                    if m.endswith(":free") and p.get("prompt") == p.get("completion") == "0"
                ]
            save(file, {"utc": stamp, "url": URLS[k], "rows": rows})
    if changes:
        log = ROOT / now.strftime("change-%Y%m%dT%H%M%S%fZ.json")
        save(log, changes)
        report["changes_file"] = log.name
    save(ROOT / "latest.json", report)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
