"""隔离启动 Pi 和 OpenCode。只有本机转发器知道上游凭据和请求额度。"""

import json
import os
import secrets
import shutil
import subprocess
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import billing
import quota


def encode(value):
    return json.dumps(value, ensure_ascii=False).encode()


def command(harness, model, url, token, home, env):
    npm = Path(os.getenv("DESK_NPM_MODULES") or Path(os.getenv("APPDATA", str(Path.home()))) / "npm/node_modules")
    if harness == "pi":
        config = {
            "providers": {
                "duo": {
                    "baseUrl": url,
                    "api": "openai-completions",
                    "apiKey": token,
                    "models": [{"id": model, "name": model}],
                }
            }
        }
        (home / "models.json").write_bytes(encode(config))
        script = npm / "@earendil-works/pi-coding-agent/dist/bundle/cli.js"
        pi = [shutil.which("node") or "node", str(script)] if script.exists() else ["pi"]
        return [
            *pi,
            "--offline",
            "--agent-dir",
            str(home),
            "--no-session",
            "--no-mcp",
            "--no-context-files",
            "--no-tools",
            "--no-skills",
            "--no-extensions",
            "--no-prompt-templates",
            "--no-themes",
            "--no-approve",
            "--provider",
            "duo",
            "--model",
            model,
            "--print",
        ]
    if harness not in ("opencode", "opencode-acp"):
        raise ValueError("未知执行器")
    selected = "duo/" + model
    config = opencode_config(model, url, token)
    env["OPENCODE_CONFIG"] = str(home / "opencode.json")
    Path(env["OPENCODE_CONFIG"]).write_bytes(encode(config))
    exe = npm / "opencode-ai/bin/opencode.exe"
    if harness == "opencode-acp":
        cli = Path(os.getenv("DESK_ACPX_CLI") or Path(__file__).resolve().parent / "node_modules/acpx/dist/cli.js")
        if not cli.is_file() or not exe.is_file():
            raise ValueError("缺少项目 acpx 或本机 OpenCode 可执行文件")
        # Windows 上 acpx 需要 argv，禁用字符串命令和隐式安装。
        directory = home / ".acpx"
        directory.mkdir()
        profile = {"agents": {"opencode": {"argv": [str(exe), "acp", "--pure"]}}}
        (directory / "config.json").write_bytes(encode(profile))
        return [
            shutil.which("node") or "node",
            str(cli),
            "--format",
            "json",
            "--json-strict",
            "--deny-all",
            "--no-fs",
            "--no-terminal",
            "--timeout",
            "105",
            "--prompt-retries",
            "0",
            "opencode",
            "exec",
        ]
    return [
        str(exe) if exe.exists() else "opencode",
        "run",
        "--pure",
        "--model",
        selected,
        "--title",
        "DuoAgent",
        "--format",
        "json",
    ]


def opencode_config(model, url, token):
    selected = "duo/" + model
    return {
        "model": selected,
        "small_model": selected,
        "enabled_providers": ["duo"],
        "provider": {
            "duo": {
                "npm": "@ai-sdk/openai-compatible",
                "name": "Duo",
                "options": {"baseURL": url, "apiKey": token},
                "models": {model: {"name": model}},
            }
        },
        "permission": {"*": "deny"},
        "share": "disabled",
        "agent": {"title": {"disable": True}, "summary": {"disable": True}},
    }


def acp_text(raw, model):
    """只接受指定模型、同一新会话的一轮完整文本。"""
    session = prompt = None
    finished = False
    chunks = []
    for line in raw.splitlines():
        event = json.loads(line)
        if not isinstance(event, dict) or event.get("jsonrpc") != "2.0" or "error" in event:
            raise ValueError("ACP 事件出错")
        result = event.get("result", {})
        params = event.get("params", {})
        if not isinstance(result, dict) or not isinstance(params, dict):
            raise TypeError("ACP 事件格式错误")
        if "sessionId" in result:
            models = [o["currentValue"] for o in result.get("configOptions", []) if o["id"] == "model"]
            if session or models != ["duo/" + model] or not result["sessionId"]:
                raise ValueError("ACP 会话或模型不匹配")
            session = result["sessionId"]
        if event.get("method") == "session/prompt":
            if not session or params.get("sessionId") != session or prompt is not None:
                raise ValueError("ACP 请求不匹配")
            prompt = event["id"]
        if event.get("method") == "session/request_permission":
            raise ValueError("ACP 禁止工具授权")
        update = params.get("update", {})
        if isinstance(update, dict) and update.get("sessionUpdate") in (
            "tool_call",
            "tool_call_update",
        ):
            raise ValueError("ACP 不接收工具调用")
        if isinstance(update, dict) and update.get("sessionUpdate") == "agent_message_chunk":
            if finished or prompt is None or params.get("sessionId") != session:
                raise ValueError("ACP 响应不匹配")
            chunks.append(update["content"]["text"])
        if "stopReason" in result:
            if (
                finished
                or prompt is None
                or event.get("id") != prompt
                or result["stopReason"] != "end_turn"
            ):
                raise ValueError("ACP 中断或未正常结束")
            finished = True
    if not finished:
        raise ValueError("ACP 缺少结束事件")
    return "".join(chunks).strip()


def request_body(route, messages, limit, tools=None):
    body = {"model": route["model"], "messages": messages, "max_tokens": limit, "stream": False}
    if tools:
        body["tools"] = tools
    if route.get("thinking_off"):
        body["thinking"] = {"type": "disabled"}
    data = encode(body)
    if len(data) > 96000:
        raise ValueError("请求超过 96 KB，请拆分")
    return data


def request_model(route, messages, limit, tools=None):
    data = request_body(route, messages, limit, tools)
    req = urllib.request.Request(
        route["base"].rstrip("/") + "/chat/completions",
        data,
        {"Content-Type": "application/json", "Authorization": "Bearer " + route["key"]},
    )
    if quota.kind(route) == "pack":
        import zhipu

        if tools:
            raise ValueError("体验包仅启用纯文本")
        ticket = zhipu.reserve(route, len(data), limit)
        with urllib.request.build_opener(urllib.request.ProxyHandler({}), billing.NoRedirect).open(
            req, timeout=110
        ) as response:
            result = json.loads(response.read(2000000))
        zhipu.settle(ticket, result, limit)
        return result
    if quota.kind(route) in ("free", "glm-free"):
        if tools or type(limit) is not int or not 1 <= limit <= 8192:
            raise ValueError("免费通道只支持单轮文字任务")
        # 时间窗在实际发送时再校验一次，防止预览或上一步执行跨过 07:00。
        with (
            quota.record(route),
            urllib.request.build_opener(billing.NoRedirect).open(req, timeout=90) as response,
        ):
            return json.loads(response.read(2000000))
    ticket = billing.reserve(route, len(data), limit)
    with urllib.request.build_opener(billing.NoRedirect).open(req, timeout=90) as response:
        result = json.loads(response.read(2000000))
    billing.settle(ticket, result, limit)
    return result


def complete(route, messages, limit):
    result = request_model(route, messages, limit)
    choice = result["choices"][0]
    if choice["finish_reason"] != "stop" or not choice["message"].get("content"):
        raise ValueError("输出为空、被截断或未正常结束")
    return choice["message"]["content"], result.get("usage", {})


def serve(route, marker, stats, token, limit, mock):
    class Relay(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            size = int(self.headers.get("Content-Length", "0"))
            if (
                self.path != "/v1/chat/completions"
                or not 0 < size < 160000
                or self.headers.get("Authorization") != "Bearer " + token
            ):
                return self.send_error(403)
            data = json.loads(self.rfile.read(size))
            messages = data["messages"]
            if (
                data["model"] != route["model"]
                or marker not in str(messages[-1]["content"])
                or not stats["lock"].acquire(blocking=False)
            ):
                return self.send_error(400, "Unexpected or duplicate request")
            try:
                if mock is None:
                    stats["requests"] = 1
                    # 丢弃执行器自动附加的机器信息，只发送指定的任务正文。
                    answer, usage = complete(
                        route, [{"role": "user", "content": stats["prompt"]}], limit
                    )
                else:
                    answer, usage = mock(messages), {}
                stats["usage"] = {
                    k: usage[k] for k in ("prompt_tokens", "completion_tokens") if k in usage
                }
                stats["reply"] = answer
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for delta, stop in [({"role": "assistant", "content": answer}, None), ({}, "stop")]:
                    chunk = {
                        "id": "duo",
                        "object": "chat.completion.chunk",
                        "created": 1,
                        "model": route["model"],
                        "choices": [{"index": 0, "delta": delta, "finish_reason": stop}],
                    }
                    self.wfile.write(b"data: " + encode(chunk) + b"\n\n")
                self.wfile.write(b"data: [DONE]\n\n")
            except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
                if isinstance(exc, urllib.error.HTTPError):
                    stats["error"] = f"上游 HTTP {exc.code}"
                elif type(exc) is ValueError:
                    stats["error"] = str(exc)
                else:
                    stats["error"] = type(exc).__name__
                self.send_error(400, "Model request failed")

    return Relay


def run(route, prompt, limit, stats, mock=None):
    token, marker = secrets.token_hex(24), secrets.token_hex(10)
    stats.update(requests=0, lock=threading.Lock(), prompt=prompt)
    relay = serve(route, marker, stats, token, limit, mock)
    with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(("127.0.0.1", 0), relay) as server:
        home = Path(tmp)
        work = home / "work"
        work.mkdir()
        env = {
            k: os.environ[k]
            for k in ("SystemRoot", "WINDIR", "PATH", "PATHEXT", "SYSTEMDRIVE", "ComSpec")
            if k in os.environ
        }
        env.update(
            dict.fromkeys(
                (
                    "HOME",
                    "USERPROFILE",
                    "APPDATA",
                    "LOCALAPPDATA",
                    "TMP",
                    "TEMP",
                    "XDG_CONFIG_HOME",
                    "XDG_CACHE_HOME",
                    "XDG_DATA_HOME",
                    "XDG_STATE_HOME",
                ),
                tmp,
            )
        )
        env.update(
            OPENCODE_DISABLE_MODELS_FETCH="true",
            OPENCODE_DISABLE_AUTOUPDATE="true",
            OPENCODE_DISABLE_DEFAULT_PLUGINS="true",
            OPENCODE_DISABLE_SHARE="true",
            OPENCODE_DISABLE_CLAUDE_CODE="true",
            HTTP_PROXY="http://127.0.0.1:1",
            HTTPS_PROXY="http://127.0.0.1:1",
            NO_PROXY="localhost,127.0.0.1",
        )
        url = f"http://127.0.0.1:{server.server_port}/v1"
        args = command(route["harness"], route["model"], url, token, home, env)
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            proc = subprocess.run(
                args,
                cwd=work,
                env=env,
                input=(marker + "\n" + prompt).encode(),
                capture_output=True,
                timeout=120,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                check=False,
            )
        finally:
            server.shutdown()
            thread.join()
        if "error" in stats:
            raise RuntimeError(stats["error"])
        out = proc.stdout.decode("utf-8", "replace").strip()
        if route["harness"] == "opencode-acp":
            out = acp_text(out, route["model"])
        elif route["harness"] == "opencode":
            events = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
            out = "".join(e["part"]["text"] for e in events if e["type"] == "text").strip()
            if any(e["type"] == "error" for e in events):
                out = ""
        if proc.returncode or not out or out != stats.get("reply", "").strip():
            raise RuntimeError(route["harness"] + " 未完整返回结果")
        return out
