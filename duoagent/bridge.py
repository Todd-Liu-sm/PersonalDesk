"""仅供本机喜鹊调用的两个纯文本上游。绝不映射现金服务。"""

import json
import secrets
import time

import gateway
import quota
import workers
from providers import CONFIG, authorize


def answer(body):
    model = body["model"]
    messages = body["messages"]
    limit = body.get("max_completion_tokens", body.get("max_tokens", 2048))
    if (
        model not in gateway.LOCAL
        or not isinstance(messages, list)
        or not 1 <= len(messages) <= 64
        or type(limit) is not int
        or limit <= 0
        or body.get("tools")
        or body.get("functions")
        or body.get("n", 1) != 1
        or type(body.get("stream", False)) is not bool
    ):
        raise ValueError("只支持单份纯文本回复")
    limit = min(8192, limit)
    items = []
    for msg in messages:
        role, content = msg["role"], msg["content"]
        if isinstance(content, list):
            if not all(p.get("type") == "text" for p in content):
                raise ValueError("不支持附件")
            content = "\n".join(p["text"] for p in content)
        if role not in ("system", "developer", "user", "assistant") or not isinstance(content, str):
            raise ValueError("不支持的消息类型")
        items.append({"role": role, "content": content})
    if items[-1]["role"] != "user" or not items[-1]["content"].strip():
        raise ValueError("末条应为用户文字")
    route = CONFIG["routes"][model]
    if quota.kind(route) == "cash" or route["harness"] not in ("doubao-cli", "pi"):
        raise ValueError("来源已改变")
    quota.preflight(route)
    prompt = (
        items[0]["content"]
        if len(items) == 1
        else ("请根据以下对话回答最后一条用户消息。\n" + json.dumps(items, ensure_ascii=False))
    )
    if len(prompt) > 19000:
        raise ValueError("请将对话缩短至 19000 字符以内")
    if model == "doubao-cli":
        return quota.run_cli(route, prompt, limit, {})
    return workers.complete(authorize(route), items, limit)[0]


def response(body, text):
    shared = {
        "id": "chatcmpl-" + secrets.token_hex(12),
        "created": int(time.time()),
        "model": body["model"],
    }
    msg = {"role": "assistant", "content": text}
    if not body.get("stream"):
        choice = {"index": 0, "message": msg, "finish_reason": "stop"}
        return workers.encode(
            dict(**shared, object="chat.completion", choices=[choice])
        ), "application/json"
    chunks = []
    for delta, stop in [(msg, None), ({}, "stop")]:
        choice = {"index": 0, "delta": delta, "finish_reason": stop}
        event = dict(**shared, object="chat.completion.chunk", choices=[choice])
        chunks.append(b"data: " + workers.encode(event) + b"\n\n")
    return b"".join(chunks) + b"data: [DONE]\n\n", "text/event-stream"
