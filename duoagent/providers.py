"""只按指定服务取得凭据，不将凭据传给执行器或写入报告。"""

import json
import os
import re
from pathlib import Path

import zhipu

CONFIG = json.loads(Path(__file__).with_name("routes.json").read_text(encoding="utf-8"))
# 只允许机主显式配置的 HTTPS 地址。没有配置时不接触第三方夜间服务。
night_base = os.getenv("DUO_QWEN_BASE", "").rstrip("/")
if re.fullmatch(r"https://[A-Za-z0-9.-]+(?::[0-9]{1,5})?(?:/[A-Za-z0-9_.-]+)*", night_base):
    CONFIG["routes"]["qwen"]["base"] = night_base
for entry in CONFIG["routes"].values():
    if "model_env" in entry:
        entry["model"] = os.environ.get(entry["model_env"], "").strip()
SOURCES = {
    "deepseek-api": "https://api.deepseek.com/v1",
}


def authorize(route):
    route = route.copy()
    if route.get("env") == "DUO_QWEN_KEY" and route["base"] == "https://example.invalid/v1":
        raise ValueError("可选夜间路由尚未配置，请先填写自己的服务地址")
    if not route["model"]:
        raise ValueError("缺少模型或接入点 ID " + route["model_env"])
    key = os.environ.get(route["env"])
    if route["env"] == "ZHIPU_API_KEY":
        if route["base"] != zhipu.BASE:
            raise ValueError("智谱凭据只能用于官方地址")
        key = zhipu.key()
    name = route.get("provider")
    if not key and name and route["base"] == SOURCES.get(name):
        path = Path.home() / ".config/opencode/opencode.json"
        if path.exists():
            entry = json.loads(path.read_text(encoding="utf-8-sig"))["provider"].get(name, {})
            options = entry.get("options", {})
            if (
                route["model"] in entry.get("models", {})
                and options.get("baseURL", "").rstrip("/") == route["base"]
            ):
                key = options.get("apiKey")
                if key and key.startswith("{env:") and key.endswith("}"):
                    key = os.environ.get(key[5:-1])
    if not key or key.startswith(("{", "!", "$")):
        raise ValueError("缺少可用配置 " + route["env"])
    route["key"] = key
    return route
