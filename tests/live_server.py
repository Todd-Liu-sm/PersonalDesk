"""启动真实服务进程，端口由操作系统分配，不使用用户库。"""

import json
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def service(directory, exe=None):
    directory = Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    command = [str(exe)] if exe else [sys.executable, "-B", "-X", "utf8", str(ROOT / "start.py")]
    p = subprocess.Popen(
        command + ["--data-dir", str(directory), "--no-open"],
        cwd=ROOT,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    client = None
    try:
        end = time.monotonic() + 40
        while not (directory / "endpoint.json").exists():
            if p.poll() is not None or time.monotonic() > end:
                raise RuntimeError(f"服务未就绪，进程状态 {p.poll()}")
            time.sleep(0.08)
        port = json.loads((directory / "endpoint.json").read_bytes())["port"]
        token = (directory / "owner.key").read_text(encoding="ascii")
        base = f"http://127.0.0.1:{port}"
        client = httpx.Client(
            base_url=base, trust_env=False, timeout=90, headers={"Authorization": "Bearer " + token}
        )
        yield client, base, token
    finally:
        if client:
            try:
                client.post("/api/quit", json={})
                p.wait(timeout=12)
            except httpx.HTTPError, subprocess.TimeoutExpired:
                pass
            client.close()
        if p.poll() is None:
            p.terminate()
            p.wait(timeout=10)


def ok(r):
    assert r.status_code == 200, (r.status_code, r.text[:200])
    return r.json()


def import_files(client, key, files, source="工作", mode="auto"):
    base = "/api/" + key
    preview = ok(
        client.post(
            base + "/preview",
            data={"source": source, "mode": mode},
            files=[("files", item) for item in files],
        )
    )
    assert preview["valid"], preview
    return ok(client.post(base + "/import", json={"ticket": preview["ticket"]}))


def authorize(client, key, item, can_write=False, follow=True):
    conf = ok(
        client.post(
            f"/api/{key}/grants",
            json={
                "items": [{"id": item["id"], "stamp": item["stamp"]}],
                "label": "测试接入",
                "follow": follow,
                "annotate": can_write,
            },
        )
    )
    return conf["id"], json.loads(conf["config"]["stdio"])["mcpServers"]["cangye"]
