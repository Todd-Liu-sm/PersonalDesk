"""动态目录仅接受已有登录通道内的低档文本型号。来源、命令和密钥均不能来自目录。"""

import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "artifacts" / "duoagent"
STATE = ROOT / "discovery.json"


def read(file=STATE):
    try:
        data = json.loads(file.read_bytes())
        return data if isinstance(data, dict) else {}
    except ValueError, OSError:
        return {}


def eligible(model):
    return bool(
        isinstance(model, str)
        and re.fullmatch(r"(?:trae-cn|qwenwork|doubao-cli)/[a-zA-Z0-9][a-zA-Z0-9_.-]{1,79}", model)
        and re.search(r"(?i)(?:^|[-_.])(flash|lite|turbo)(?:[-_.]|$)", model)
        and not re.search(
            r"(?i)(max|pro|plus|think|vision|image|audio|video|high|preview|agent|search|tool|experimental)",
            model,
        )
    )


def alias(model):
    return "new-" + hashlib.sha256(model.encode()).hexdigest()[:14]


def register(model, config, gateway, quota):
    if not eligible(model):
        raise ValueError("未获自动接入许可")
    via = alias(model)
    if model.startswith("doubao-cli/"):
        route = {
            "harness": "doubao-cli",
            "model": model.split("/")[1],
            "base": "https://www.doubao.com",
        }
    else:
        route = {"harness": "magpie", "model": model, "base": gateway.BASE}
        gateway.SUBS[via] = model
        gateway.MODELS[via] = model
    quota.CLI_MODELS[route["harness"]][1].add(route["model"])
    config["routes"][via] = route
    return via


def sync(config, gateway, quota):
    for model in read().get("active", [])[:32]:
        if eligible(model):
            register(model, config, gateway, quota)
