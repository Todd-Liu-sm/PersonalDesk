"""在隔离目录验证 stdio 的工具清单、首调、空闲退出、复用和客户端断开。"""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

HOME = Path.home() / ".duoagent"
ROOT = HOME / "mcp-idle-v1"
PINNED = HOME / "mcp-pinned-v1"
NODE = Path(shutil.which("node.exe") or "node.exe")
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
EXE = "duo-mcp.exe"


@contextmanager
def service(command, folder):
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {
            "PATH",
            "SYSTEMROOT",
            "COMSPEC",
            "WINDIR",
            "PATHEXT",
            "TEMP",
            "TMP",
            "PROGRAMFILES",
            "PROGRAMFILES(X86)",
            "PROGRAMW6432",
            "SYSTEMDRIVE",
        }
    }
    env.update(
        HOME=str(folder),
        USERPROFILE=str(folder),
        APPDATA=str(folder),
        LOCALAPPDATA=str(folder),
        MEMORY_FILE_PATH=str(folder / "isolated.jsonl"),
    )
    local = socket.socket()
    local.bind(("127.0.0.1", 0))
    local.listen(4)
    env.update(
        MYSQL_HOST="127.0.0.1",
        MYSQL_PORT=str(local.getsockname()[1]),
        MYSQL_USER="synthetic",
        MYSQL_PASS="local",
        MYSQL_DB="test",
        PLAYWRIGHT_MCP_BROWSER="chrome",
        PLAYWRIGHT_MCP_USER_DATA_DIR=str(folder / "edge-test"),
        PLAYWRIGHT_MCP_HEADLESS="true",
    )
    if any("mcp-server-mysql" in str(x) for x in command):
        env["npm_package_version"] = "2.0.9"
    if any("playwright" in str(part) for part in command):
        env.update(
            {
                k: v
                for k, v in os.environ.items()
                if k.upper()
                in {
                    "HOME",
                    "USERPROFILE",
                    "APPDATA",
                    "LOCALAPPDATA",
                    "USERDOMAIN",
                    "USERNAME",
                    "PROGRAMDATA",
                    "PROCESSOR_ARCHITECTURE",
                    "NUMBER_OF_PROCESSORS",
                    "OS",
                }
            }
        )
        env["PLAYWRIGHT_MCP_BROWSER"] = "msedge"
        env["PLAYWRIGHT_MCP_TIMEOUT_ACTION"] = "6000"
    p = subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        cwd=folder,
        env=env,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    guard = threading.Timer(60, p.kill)
    guard.start()
    try:
        yield p
    finally:
        guard.cancel()
        p.stdin.close()
        try:
            p.wait(timeout=6)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        p.stdout.close()
        local.close()


def rpc(p, seq, method, **params):
    v = {"jsonrpc": "2.0", "method": method, "params": params}
    if seq is not None:
        v["id"] = seq
    p.stdin.write(json.dumps(v).encode() + b"\n")
    p.stdin.flush()
    if seq is None:
        return None
    while line := p.stdout.readline():
        response = json.loads(line)
        if response.get("id") == seq:
            if "error" in response:
                raise ValueError(f"{method} error {response['error']['code']}")
            return response["result"]
    raise RuntimeError("no reply: " + method)


def hello(p, version):
    h = rpc(
        p,
        1,
        "initialize",
        protocolVersion=version,
        capabilities={},
        clientInfo={"name": "duo-check", "version": "1"},
    )
    rpc(p, None, "notifications/initialized")
    return h


def measure(service_name, entry, folder):
    versions = []
    with service([NODE, entry], folder) as p:
        first = hello(p, PROTOCOLS[0])
        tools = rpc(p, 2, "tools/list")
        assert not tools.get("nextCursor") and tools["tools"]
        lists = {}
        if service_name == "context7":
            for method in ("resources/list", "prompts/list", "resources/templates/list"):
                lists[method] = rpc(p, 3, method)
        elif service_name == "mysql":
            lists["resources/list"] = {"resources": []}
    for v in PROTOCOLS:
        with service([NODE, entry], folder) as p:
            actual = hello(p, v)
            if (
                actual["protocolVersion"] == v
                and dict(actual, protocolVersion=first["protocolVersion"]) == first
            ):
                versions.append(v)
    assert versions
    return {
        "Node": str(NODE),
        "Entry": entry,
        "Versions": versions,
        "Hello": first,
        "Tools": tools,
        "Lists": lists,
        "Idle": 90 if service_name != "playwright" else 45,
    }


def status(root, p):
    path = root / "status" / f"{p.pid}.json"
    for _ in range(50):
        try:
            return json.loads(path.read_bytes())
        except OSError, ValueError:
            time.sleep(0.02)
    raise RuntimeError("missing process state")


def test(name, m, folder):
    out = folder / (name + ".json")
    out.write_text(json.dumps(dict(m, Idle=2)), encoding="utf8")
    with service([folder / EXE, "test", name], folder) as p:
        h = hello(p, m["Hello"]["protocolVersion"])
        tools = rpc(p, 2, "tools/list")
        assert h == m["Hello"] and tools == m["Tools"]
        assert status(folder, p)["worker"] == 0
        if name == "sequential-thinking":
            args = {
                "thought": "验算",
                "thoughtNumber": 1,
                "totalThoughts": 2,
                "nextThoughtNeeded": True,
            }
            answer = rpc(p, 3, "tools/call", name="sequentialthinking", arguments=args)
            assert not answer.get("isError"), "sequential"
            time.sleep(3.5)
            assert status(folder, p)["status"] == "session"
            args.update(thoughtNumber=2, nextThoughtNeeded=False)
            assert not rpc(p, 4, "tools/call", name="sequentialthinking", arguments=args).get("isError")
        elif name == "playwright":
            answer = rpc(p, 3, "tools/call", name="browser_tabs", arguments={"action": "list"})
            assert not answer.get("isError"), str(answer)[-360:]
            time.sleep(3)
            assert status(folder, p)["status"] == "session"
            assert not rpc(p, 4, "tools/call", name="browser_close", arguments={}).get("isError")
        elif name == "memory":
            assert not rpc(p, 3, "tools/call", name="read_graph", arguments={}).get("isError")
        else:
            # 无效参数在服务本地被拒绝，验证真实请求转发，不请求第三方。
            try:
                r = rpc(p, 3, "tools/call", name="duo_test_nonexistent", arguments={})
                assert r.get("isError")
            except ValueError as exc:
                assert "tools/call error" in str(exc)
        pid = status(folder, p)["worker"]
        assert pid
        for i in range(60):
            if not status(folder, p)["worker"]:
                break
            assert rpc(p, 100 + i, "ping") == {}
            time.sleep(0.2)
        assert not status(folder, p)["worker"]
        assert rpc(p, 5, "tools/list") == tools
        try:
            rpc(p, 6, "tools/call", name="duo_test_nonexistent", arguments={})
        except ValueError as exc:
            assert "tools/call error" in str(exc)
        pid2 = status(folder, p)["worker"]
        assert pid2 and pid != pid2
    assert not (folder / "status" / f"{p.pid}.json").exists()
    print(name, len(tools["tools"]), m["Versions"], "OK", flush=True)


def main():
    entries = json.loads((PINNED / "verified.json").read_bytes())
    if (ROOT / "extra.config").exists():
        entries.update(json.loads((ROOT / "extra.config").read_bytes()))
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        folder = Path(tmp)
        (folder / "status").mkdir()
        shutil.copyfile(os.environ.get("DUO_TEST_EXE", ROOT / EXE), folder / EXE)
        for name, item in entries.items():
            if sys.argv[1:] and name not in sys.argv[1:]:
                continue
            m = measure(name, item["entry"], folder)
            if name == "memory":
                m["Memory"] = item["Memory"]
            assert len(m["Tools"]["tools"]) == item["tools"], len(m["Tools"]["tools"])
            test(name, m, folder)
            target = ROOT / (name + ".json")
            raw = json.dumps(m, ensure_ascii=False)
            if target.exists():
                prior = json.loads(target.read_bytes())
                if prior != m:
                    if "Lists" in prior or dict(prior, Lists=m["Lists"]) != m:
                        raise RuntimeError("清单有变化，请复核")
                    target.write_text(raw, encoding="utf8")
            if not target.exists():
                target.write_text(raw, encoding="utf8")


if __name__ == "__main__":
    main()
