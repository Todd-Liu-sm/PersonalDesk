"""本机喜鹊网关。独立配置，只允许显式选中的订阅，不接入现金 API。"""

import argparse
import atexit
import hashlib
import json
import os
import secrets
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import billing

ROOT = Path(__file__).resolve().parents[1]
EXE = ROOT / ".local/duoagent/tools/magpie-0.1.7859/magpie.exe"
DIGEST = "99a773ae0e96d9cafec2f68bfb21385cbb34da4c0286f18e45130401d7c5a02b"
HOME = Path.home() / ".duoagent/magpie"
ADDRESS = "127.0.0.1:17864"
BASE = "http://" + ADDRESS + "/v1"
SUBS = {"qwenwork": "qwenwork/flash", "trae-cn": "trae-cn/Doubao-Seed-Code"}
SUBS.update({"qwenwork-ds": "qwenwork/deepseek-flash", "trae-flash": "trae-cn/glm-5.3-flash"})
LOCAL = {"doubao-cli": "duoagent/doubao-cli", "qwen": "duoagent/qwen"}
MODELS = {**SUBS, **LOCAL}
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), billing.NoRedirect)
_process = None
_status = {"models": [], "accounts": {}, "state": "离线"}
_refresh = threading.Lock()
_last = 0


def environment():
    allowed = {
        "SYSTEMROOT",
        "WINDIR",
        "SYSTEMDRIVE",
        "PATH",
        "PATHEXT",
        "COMSPEC",
        "TEMP",
        "TMP",
        "PROGRAMDATA",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "USERNAME",
        "COMPUTERNAME",
        "PROCESSOR_ARCHITECTURE",
        "NUMBER_OF_PROCESSORS",
    }
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "MAGPIE_HOME"):
        env[key] = str(HOME)
    return dict(env, MAGPIE_ADDR=ADDRESS, DO_NOT_TRACK="1", MAGPIE_NO_TELEMETRY="1")


def verify():
    if not EXE.is_file() or not HOME.is_dir():
        raise ValueError("未安装工作台专用的喜鹊网关")
    with EXE.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != DIGEST:
            raise ValueError("喜鹊程序版本或摘要已变更，需重新核验")


def command(*args, stdin=None):
    result = subprocess.run(
        [str(EXE), *args],
        input=(stdin or "").encode(),
        check=False,
        capture_output=True,
        timeout=40 if args[0] == "accounts" else 15,
        cwd=HOME,
        env=environment(),
        creationflags=FLAGS,
    )
    if result.returncode:
        raise ValueError("喜鹊配置命令失败，未向模型发送内容")
    return result.stdout.decode("utf-8")


def issue(models, ttl="5m"):
    if not models or not set(models) <= set(MODELS.values()):
        raise ValueError("模型不在本机许可范围内")
    verify()
    result = json.loads(
        command(
            "gateway-key",
            "issue",
            "--name",
            "DuoAgent",
            "--ttl",
            ttl,
            "--models",
            ",".join(models),
            "--json",
        )
    )
    if set(result.get("models", [])) != set(models) or not result.get("key"):
        raise ValueError("未取得限定模型的临时密钥")
    return {"key": result["key"], "expires": result["expires"]}


def request(path, key, body=None, timeout=5):
    req = urllib.request.Request(
        BASE + path,
        json.dumps(body, ensure_ascii=False).encode() if body is not None else None,
        {"Authorization": "Bearer " + key, "Content-Type": "application/json"},
    )
    try:
        with OPENER.open(req, timeout=timeout) as resp:
            return json.loads(resp.read(2_000_000))
    except urllib.error.HTTPError as exc:
        exc.close()
        raise ValueError(f"喜鹊返回 HTTP {exc.code}，请检查登录、模型和积分，未重发") from None
    except OSError, ValueError:
        raise ValueError("喜鹊未正常返回，请查看用量，未重发") from None


def invoke(model, prompt, limit, stats):
    if model not in SUBS.values():
        raise ValueError("只允许指定的订阅模型")
    key = issue([model])["key"]
    body = {
        "messages": [{"role": "user", "content": prompt}],
        "model": model,
        "max_tokens": limit,
        "stream": False,
    }
    stats["requests"] = 1
    result = request("/chat/completions", key, body, timeout=180)
    choices = result.get("choices") or []
    if not choices or choices[0].get("finish_reason") != "stop":
        raise ValueError("订阅回复未正常结束，请检查积分与任务")
    message = choices[0]["message"]
    answer = message.get("content")
    if message.get("tool_calls") or not isinstance(answer, str) or not answer.strip():
        raise ValueError("订阅没有返回有效的纯文本结果")
    return answer.strip()


def health():
    try:
        with OPENER.open(BASE + "/models", timeout=1):
            return "unsafe"
    except urllib.error.HTTPError as exc:
        exc.close()
        return "locked" if exc.code in (401, 403) else "unsafe"
    except OSError:
        return "offline"


def stop():
    if _process and _process.poll() is None:
        _process.terminate()
        _process.wait(timeout=8)


def start():
    """只在工作台主进程调用，不修改用户单独安装的网关。"""
    global _process
    verify()
    if health() != "offline":
        raise ValueError("17864 端口已有服务，未向其发送密钥")
    secret = secrets.token_urlsafe(36)
    command("lan", "localkey", "on")
    command("provider", "key", "duoagent", "-", stdin=secret + "\n")
    _process = subprocess.Popen(
        [str(EXE), "serve"],
        cwd=HOME,
        env=environment(),
        creationflags=FLAGS,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    atexit.register(stop)
    for _ in range(40):
        if _process.poll() is not None:
            break
        state = health()
        if state == "locked":
            return secret
        if state == "unsafe":
            break
        time.sleep(0.2)
    stop()
    raise ValueError("喜鹊未通过本机鉴权检查")


def list_models():
    if health() != "locked":
        raise ValueError("网关未启动或鉴权不可用")
    key = issue(list(MODELS.values()))["key"]
    return [row["id"] for row in request("/models", key)["data"] if row["id"] in MODELS.values()]


def account_status(rows):
    # 只向界面公开额度。不要存储或转发账号名、邮箱、手机号和完整原始响应。
    result = {}
    for row in rows:
        alias = row.get("agent")
        if alias not in SUBS or not row.get("active") or not row.get("on"):
            continue
        credits = next((w for w in row.get("windows") or [] if w.get("unit") == "credits"), {})
        value = credits.get("balance")
        unit = "积分"
        if value is None:
            value, unit = credits.get("remaining"), "%"
        if type(value) not in (int, float) or not 0 <= value <= 1e12:
            continue
        result[alias] = {"value": round(value, 3), "unit": unit, "readAt": row.get("readAt", "")[:19]}
    return result


def quota_cache(view=None):
    """只复用两分钟内的去标识读数，绝不缓存网关密钥。"""
    with billing.transaction() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS quota_snapshot(id INTEGER PRIMARY KEY, at REAL, data TEXT)"
        )
        if view is not None:
            db.execute(
                "INSERT OR REPLACE INTO quota_snapshot VALUES(1,?,?)", (time.time(), json.dumps(view))
            )
            return None
        row = db.execute("SELECT at,data FROM quota_snapshot WHERE id=1").fetchone()
        if row and 0 <= time.time() - row["at"] <= 120:
            data = json.loads(row["data"])
            if data.get("accounts") and data.get("models"):
                return data
    return None


def refresh():
    global _status, _last
    if not _refresh.acquire(blocking=False):
        return _status
    try:
        models = list_models()
        accounts = account_status(json.loads(command("accounts", "--json")))
        _status = {"models": models, "accounts": accounts, "state": "已连接"}
    except ValueError, TypeError, AttributeError, OSError, subprocess.SubprocessError, KeyError:
        _status = {"models": [], "accounts": {}, "state": "未取得额度"}
    finally:
        _last = time.monotonic()
        _refresh.release()
    quota_cache(_status)
    return _status


def status(force=False):
    if not _process or _process.poll() is not None:
        return {"models": [], "accounts": {}, "state": "离线"}
    if force or not _last or time.monotonic() - _last > 1800:
        if not _refresh.locked():
            threading.Thread(target=refresh, daemon=True).start()
        return dict(_status, state="正在核对")
    return _status


def choose(role, night, snapshot=None):
    if night and role in ("write", "extract"):
        return "qwen"
    alias = {"write": "qwenwork", "extract": "qwenwork", "code": "trae-cn", "test": "trae-cn"}.get(role)
    if snapshot is None:
        snapshot = status()
    if (
        alias
        and SUBS[alias] in snapshot["models"]
        and snapshot["accounts"].get(alias, {}).get("value", 0) > 0
    ):
        return alias
    return "doubao-cli"


def main():
    parser = argparse.ArgumentParser(description="检查套餐和分工，或由账号本人登录、退出喜鹊插件。")
    parser.add_argument("action", choices=("status", "login", "logout"))
    parser.add_argument("provider", choices=("qwenwork", "trae-cn"), nargs="?")
    args = parser.parse_args()
    verify()
    if args.action == "status":
        refresh()
        import strategy

        roles = ("write", "extract", "code", "test", "review", "reason")
        via = {}
        for role in roles:
            try:
                via[role] = strategy.select(role, snapshot=_status)["via"]
            except ValueError:
                via[role] = None
        print(
            json.dumps(
                {**_status, "via": via},
                ensure_ascii=False,
                indent=2,
            )
        )
        return
    if not args.provider:
        parser.error("请选择 qwenwork 或 trae-cn")
    params = ["plugin", args.action, args.provider]
    if args.action == "login" and args.provider == "trae-cn":
        params.append("1")
    # 仅在用户主动登录时打开官方授权页，不输出授权链接、用户标识和账号凭据。
    result = subprocess.run(
        [str(EXE), *params],
        cwd=HOME,
        env=environment(),
        capture_output=True,
        timeout=360,
        creationflags=FLAGS,
        check=False,
    )
    if result.returncode:
        raise SystemExit("账号操作未完成，请确认浏览器授权和网络状态。")
    print("账号操作已完成，请在工作台刷新额度。")


if __name__ == "__main__":
    main()
