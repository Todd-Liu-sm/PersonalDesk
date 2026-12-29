"""新用户环境下的图形回归。只在临时配置和临时资料库中运行。"""

import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from tests.live_server import import_files, service

ROOT = Path(__file__).resolve().parents[1]


def run():
    base = ROOT / "build"
    base.mkdir(exist_ok=True)
    profile = Path(tempfile.mkdtemp(prefix="profile-", dir=base))
    local, roaming = profile / "Local", profile / "Roaming"
    for path in (local, roaming, profile / ".agents/skills/sample", profile / ".codex/plugins/cache/demo/test/1"):
        path.mkdir(parents=True)
    (profile / ".agents/skills/sample/SKILL.md").write_text("---\nname: sample\ndescription: 测试\n---\nHello", "utf8")
    (profile / ".codex/config.toml").write_text('[mcp_servers.personal_desk]\ncommand="fixture"\n', "utf8")
    exe = Path(sys.argv[1]).resolve() if len(sys.argv)>1 else None
    backend = exe.parent / "resources/Cangye/Cangye.exe" if exe else None
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port = sock.getsockname()[1]
    env = dict(os.environ, PERSONAL_DESK_TEST_DATA=str(profile/"tasks"), USERPROFILE=str(profile),
               HOME=str(profile), LOCALAPPDATA=str(local), APPDATA=str(roaming),
               DESK_TEST_DUO_PORT=str(port), DESK_PLAYWRIGHT=str(ROOT/".venv/Lib/site-packages/playwright/driver/package"))
    for name in list(env):
        if name.endswith(("_KEY","_TOKEN","_SECRET","_PASSWORD")) or name=="ELECTRON_RUN_AS_NODE":
            env.pop(name)
    command = ([backend] if backend else [sys.executable, "-E", "-s", "-X", "utf8", ROOT/"start.py"])
    with service(local/"Cangye",backend) as (client, _, _):
        key=client.get("/api/libraries").json()["default"]
        import_files(client,key,[("工作台测试资料.md","# 工作台测试资料\n默认使用中文整理项目的测试样例。".encode())],"Codex 记忆","memory")
        with subprocess.Popen([*command,"--desk-agents","--no-browser"],cwd=ROOT,env=env,
                              creationflags=subprocess.CREATE_NO_WINDOW) as agent:
            try:
                http = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                for _ in range(150):
                    if agent.poll() is not None:
                        raise RuntimeError("DuoAgent 启动失败")
                    try:
                        if http.open(f"http://127.0.0.1:{port}/health",timeout=1).read()==b"duoagent-desk-v1":
                            break
                    except OSError:
                        time.sleep(.2)
                else:
                    raise TimeoutError("DuoAgent 未就绪")
                for script in ("check-live.cjs","check.cjs"):
                    subprocess.run(["node","--no-warnings",ROOT/"client/desk"/script,*([exe] if exe else [])],
                                   env=env,cwd=ROOT,check=True,timeout=240)
            finally:
                if agent.poll() is None:
                    agent.terminate()


if __name__=="__main__":
    run()
