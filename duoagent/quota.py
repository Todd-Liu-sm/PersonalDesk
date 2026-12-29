"""将本机订阅与指定免费通道和按量付费 API 分开处理。"""

import json
import os
import subprocess
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path

import billing
import gateway
from providers import CONFIG
import zhipu

# 不能仅凭相同的模型名称放行另一家服务。
CLI_MODELS = {
    "magpie": (gateway.BASE, set(gateway.SUBS.values())),
    "doubao-cli": ("https://www.doubao.com", {"seed-2-2-preview", "seed-lite-7b"}),
    "trae-cli": ("https://www.trae.cn", {"Doubao-Seed-Code", "glm-5.3-flash"}),
}
NIGHT = "北京时间 23:00–次日 07:00"
QWEN = {
    "harness": "pi",
    "base": CONFIG["routes"]["qwen"]["base"],
    "model": "qwen4-35b-a3b",
    "provider": "user-qwen",
    "env": "DUO_QWEN_KEY",
}


def kind(route):
    if (
        route.get("base") == zhipu.BASE
        and route.get("model") == zhipu.PACK
        and route.get("harness") in ("opencode", "pi")
        and route.get("env") == "ZHIPU_API_KEY"
    ):
        return "pack"
    if (
        route.get("base") == zhipu.BASE
        and route.get("model") == zhipu.FREE
        and route.get("harness") in ("opencode", "pi")
        and route.get("env") == "ZHIPU_API_KEY"
    ):
        return "glm-free"
    if all(route.get(k) == v for k, v in QWEN.items()):
        return "free"
    cli = route.get("harness")
    if cli in CLI_MODELS:
        base, models = CLI_MODELS[cli]
        if route.get("base") != base or route.get("model") not in models:
            raise ValueError("订阅通道与允许的模型不匹配")
        return "credits"
    return "cash"


def night():
    return billing.now().hour not in range(7, 23)


def binary(harness):
    if harness == "magpie":
        return gateway.EXE
    root = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
    if harness == "doubao-cli":
        return root / "doubao_cli/app/current/doubao.exe"
    if harness == "trae-cli":
        return root / "Programs/TraeCLI/bin/traex.exe"
    raise ValueError("未知订阅客户端")


def preflight(route):
    mode = kind(route)
    if mode == "cash":
        billing.check_price(route)
    elif mode in ("glm-free", "pack"):
        if not zhipu.FILE.exists() and not os.getenv("ZHIPU_API_KEY"):
            raise ValueError("请在本机智谱弹窗配置模型标准 API Key")
        if mode == "pack":
            with billing.transaction() as db:
                if not zhipu.available(db, zhipu.read(), billing.now()):
                    raise ValueError("没有匹配的有效智谱资源包")
    elif mode == "free":
        if route["base"] == "https://example.invalid/v1":
            raise ValueError("可选夜间路由默认停用")
        if not night():
            raise ValueError(f"免费千问只在{NIGHT}启用，未改用付费模型")
    elif route["harness"] == "magpie":
        if gateway.health() != "locked":
            raise ValueError("请先打开 DuoAgent 工作台并检查喜鹊连接")
    elif not binary(route["harness"]).is_file():
        raise ValueError("未找到对应的官方 CLI，请先安装并登录")


def create_log(db):
    db.execute("""CREATE TABLE IF NOT EXISTS quota_runs(
       id INTEGER PRIMARY KEY, started TEXT NOT NULL, finished TEXT,
       kind TEXT NOT NULL, model TEXT NOT NULL, harness TEXT NOT NULL, state TEXT NOT NULL)""")


@contextmanager
def record(route, stats=None):
    preflight(route)
    mode = kind(route)
    if mode == "cash":
        raise ValueError("按量请求必须经过金额账本")
    with billing.transaction() as db:
        create_log(db)
        key = db.execute(
            """INSERT INTO quota_runs(started,kind,model,harness,state)
            VALUES(?,?,?,?,'started')""",
            (billing.now().isoformat(), mode, route["model"], route["harness"]),
        ).lastrowid
    state = "uncertain"
    try:
        yield
        state = "returned"
    finally:
        if stats is not None and not stats.get("requests"):
            state = "unsent"
        with billing.transaction() as db:
            db.execute(
                "UPDATE quota_runs SET state=?, finished=? WHERE id=?",
                (state, billing.now().isoformat(), key),
            )


def recent(db):
    create_log(db)
    return [dict(r) for r in db.execute("SELECT * FROM quota_runs ORDER BY id DESC LIMIT 100")]


def command(route, root):
    if kind(route) != "credits":
        raise ValueError("不是允许的订阅客户端")
    harness = route["harness"]
    exe = str(binary(harness))
    if harness == "doubao-cli":
        return [
            exe,
            "acp",
            "serve",
            "-C",
            str(root),
            "--model",
            route["model"],
            "--effort",
            "low",
        ]
    return [
        exe,
        "exec",
        "--ignore-user-config",
        "--ephemeral",
        "--skip-git-repo-check",
        "--sandbox",
        "read-only",
        "--model",
        route["model"],
        "--disallowed-tool",
        "Bash",
        "--disallowed-tool",
        "Edit",
        "--disallowed-tool",
        "Write",
        "--output-last-message",
        str(root / "answer.txt"),
        "-",
    ]


def doubao_turn(reader, writer, root, message, stats, model):
    """每单独立连接。只接收本次文本，不提供文件、终端或工具审批能力。"""
    session = None
    chunks = []

    def send(**packet):
        writer.write(json.dumps({"jsonrpc": "2.0", **packet}, ensure_ascii=False).encode() + b"\n")
        writer.flush()

    def rpc(seq, method, params):
        send(id=seq, method=method, params=params)
        while line := reader.readline(2_000_000):
            packet = json.loads(line)
            if not isinstance(packet, dict) or packet.get("jsonrpc") != "2.0":
                raise ValueError("豆包 ACP 事件格式无效")
            if "method" in packet:
                if "id" in packet:
                    send(
                        id=packet["id"],
                        error={"code": -32601, "message": "Unsupported by text-only client"},
                    )
                    raise ValueError("已拒绝豆包的工具、权限或本地资源请求")
                if packet["method"] == "session/update":
                    data = packet["params"]
                    if session and data.get("sessionId") != session:
                        raise ValueError("豆包会话不匹配")
                    update = data["update"]
                    event = update["sessionUpdate"]
                    if event in ("tool_call", "tool_call_update"):
                        raise ValueError("豆包请求调用工具，已停止纯文本派单")
                    if event == "agent_message_chunk":
                        chunk = update["content"]
                        if seq != 3 or chunk.get("type") != "text":
                            raise ValueError("豆包没有返回纯文本")
                        chunks.append(chunk["text"])
                continue
            if packet.get("id") != seq or "error" in packet:
                error = str(packet.get("error", "")).lower()
                if "network" in error or "timeout" in error or "connect" in error:
                    raise ValueError("豆包网络连接失败，未自动重发")
                if "login" in error or "auth" in error:
                    raise ValueError("请用 doubao auth status --verify 检查豆包 CLI 登录")
                raise ValueError("豆包 ACP 调用未完成，请在原客户端核对")
            return packet["result"]
        raise ValueError("豆包连接已中断，请核对原客户端")

    info = rpc(
        1,
        "initialize",
        {
            "protocolVersion": 1,
            "clientCapabilities": {},
            "clientInfo": {"name": "DuoAgent", "version": "1.0"},
        },
    )
    if info.get("protocolVersion") != 1:
        raise ValueError("豆包不支持 ACP v1")
    result = rpc(2, "session/new", {"cwd": str(root), "mcpServers": []})
    session = result["sessionId"]
    if not session or result["modes"].get("currentModeId") != "default":
        raise ValueError("豆包未开启始终确认模式，已停止")
    if result.get("models", {}).get("currentModelId") != model:
        raise ValueError("豆包实际模型与预览不符，未提交任务")
    stats["requests"] = 1
    result = rpc(
        3, "session/prompt", {"sessionId": session, "prompt": [{"type": "text", "text": message}]}
    )
    answer = "".join(chunks).strip()
    if result.get("stopReason") != "end_turn" or not answer:
        raise ValueError("豆包回复中断或为空，请核对原客户端")
    return answer


def doubao_acp(args, root, env, message, stats):
    with subprocess.Popen(
        args,
        cwd=root,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ) as proc:
        guard = threading.Timer(180, proc.kill)
        guard.start()
        try:
            return doubao_turn(
                proc.stdout, proc.stdin, root, message, stats, args[args.index("--model") + 1]
            )
        finally:
            guard.cancel()
            proc.stdin.close()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


def trae_reply(proc, root):
    if proc.returncode:
        raw = (proc.stdout + proc.stderr).decode("utf-8", "replace").lower()
        if "会员可使用 cli" in raw or "请升级权益" in raw:
            raise ValueError("当前 TRAE 登录账号缺少 CLI 会员权益。可以复制任务到 TRAE 客户端")
        if "auth_unavailable" in raw or "timeout" in raw or "无法连接" in raw:
            raise ValueError("客户端连接服务失败，请检查网络和原客户端任务记录")
        if any(k in raw for k in ("未登录", "login", "unauthorized", "登录失效")):
            raise ValueError("请先在对应的官方 CLI 中确认登录")
        if any(k in raw for k in ("积分", "quota", "credits", "subscription", "限额")):
            raise ValueError("请检查客户端的套餐权限、积分和限额")
        raise ValueError(f"TRAE 未完成，退出码 {proc.returncode}，未自动补发")
    text = (root / "answer.txt").read_text(encoding="utf-8-sig")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("未取得可核对的文本结果，请查看原客户端任务记录")
    return text.strip()


def run_cli(route, prompt, limit, stats):
    if route["harness"] == "magpie":
        with record(route, stats):
            answer = gateway.invoke(
                route["model"],
                f"只返回纯文本，不调用工具，不超过 {limit} 个字符。\n" + prompt,
                limit,
                stats,
            )
            if len(answer) > limit:
                raise ValueError("订阅返回超出字符上限，已停止后续步骤")
            return answer
    # 保留官方客户端的用户目录。只传启动所需的环境，不继承其他供应商的 API 密钥。
    keep = {
        "SYSTEMROOT",
        "WINDIR",
        "PATH",
        "PATHEXT",
        "SYSTEMDRIVE",
        "COMSPEC",
        "TEMP",
        "TMP",
        "USERPROFILE",
        "LOCALAPPDATA",
        "APPDATA",
        "HOME",
        "HOMEDRIVE",
        "HOMEPATH",
        "USERNAME",
        "PROGRAMDATA",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "PROCESSOR_ARCHITECTURE",
        "LANG",
        "ALLUSERSPROFILE",
        "COMMONPROGRAMFILES",
        "COMMONPROGRAMFILES(X86)",
        "COMMONPROGRAMW6432",
        "COMPUTERNAME",
        "OS",
        "PUBLIC",
        "PROGRAMW6432",
        "USERDOMAIN",
        "NUMBER_OF_PROCESSORS",
    }
    env = {k: v for k, v in os.environ.items() if k.upper() in keep}
    message = (
        f"仅做文本回答。不要调用工具、访问文件、联网或委派。回复不超过 {limit} 个字符。\n" + prompt
    )
    with tempfile.TemporaryDirectory(prefix="duo-task-", ignore_cleanup_errors=True) as folder:
        root = Path(folder)
        args = command(route, root)
        with record(route, stats):
            if route["harness"] == "doubao-cli":
                answer = doubao_acp(args, root, env, message, stats)
            else:
                stats["requests"] = 1
                try:
                    proc = subprocess.run(
                        args,
                        cwd=root,
                        env=env,
                        input=message.encode(),
                        capture_output=True,
                        timeout=180,
                        check=False,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                except subprocess.TimeoutExpired:
                    raise ValueError("等待 CLI 超时，任务可能仍在执行，请查原客户端。未重发") from None
                answer = trae_reply(proc, root)
            if len(answer) > limit:
                raise ValueError("客户端返回超出限定字符数，已停止后续派单。请查原客户端")
            return answer
