"""仅在断网容器内运行。经标准流交接模型消息，不接收上游凭据。"""

import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path


def send(**data):
    print(json.dumps(data, ensure_ascii=False), flush=True)


def snapshot():
    out = {}
    for name in job["files"]:
        p = Path(name)
        if not p.is_file() or p.resolve() != p.absolute() or p.stat().st_size > 80000:
            raise ValueError("文件类型或大小变化")
        out[name] = p.read_bytes().decode()
    return out


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        size = int(self.headers.get("Content-Length", 0))
        if self.path != "/v1/chat/completions" or not 0 < size <= 200000:
            return self.send_error(400)
        payload = json.loads(self.rfile.read(size))
        send(messages=payload["messages"], tools=payload.get("tools", []), files=snapshot())
        line = sys.stdin.buffer.readline()
        if not line:
            return self.send_error(400)
        answer = json.loads(line)
        calls = answer.get("tool_calls", [])
        delta = {"role": "assistant", "content": answer.get("content") or ""}
        if calls:
            delta["tool_calls"] = [dict(call, index=i) for i, call in enumerate(calls)]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for part, reason in [(delta, None), ({}, "tool_calls" if calls else "stop")]:
            chunk = {
                "id": "duo",
                "created": 1,
                "model": model,
                "object": "chat.completion.chunk",
                "choices": [{"index": 0, "delta": part, "finish_reason": reason}],
            }
            self.wfile.write(b"data: " + json.dumps(chunk).encode() + b"\n\n")
        self.wfile.write(b"data: [DONE]\n\n")


job = json.loads(sys.stdin.buffer.readline())
for name, content in job["files"].items():
    path = Path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode())
model = job["model"]
with HTTPServer(("127.0.0.1", 0), Handler) as server:
    config = job["config"]
    config["provider"]["duo"]["options"]["baseURL"] = f"http://127.0.0.1:{server.server_port}/v1"
    config["permission"] = {
        "*": "deny",
        "read": "allow",
        "edit": "allow",
        "bash": {"*": "deny", "python -B -m unittest -v": "allow"},
    }
    os.environ.update(
        HOME="/tmp",
        OPENCODE_CONFIG="/tmp/opencode.json",
        OPENCODE_DISABLE_MODELS_FETCH="true",
        OPENCODE_DISABLE_AUTOUPDATE="true",
        OPENCODE_DISABLE_DEFAULT_PLUGINS="true",
        OPENCODE_DISABLE_SHARE="true",
    )
    Path("/tmp/opencode.json").write_text(json.dumps(config))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    proc = subprocess.run(
        [
            "opencode",
            "run",
            "--pure",
            "--format",
            "json",
            "--model",
            "duo/" + model,
            "--title",
            "Duo",
            job["prompt"],
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=False,
    )
    server.shutdown()
    events = [json.loads(line) for line in proc.stdout.splitlines() if line.startswith(b"{")]
    if (
        proc.returncode
        or not any(e.get("type") == "text" for e in events)
        or any(e.get("type") == "error" for e in events)
    ):
        send(error="OpenCode 未正常结束")
        sys.exit(1)
    send(done=True, files=snapshot())
