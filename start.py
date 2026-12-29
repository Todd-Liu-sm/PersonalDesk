"""藏页启动器。Windows 可执行构建、源码运行与 stdio MCP 共用此入口。"""

import argparse
import asyncio
import json
import multiprocessing
import os
import secrets
import socket
import sys
import time
import webbrowser
from pathlib import Path


def data_path():
    base = (
        os.environ.get("LOCALAPPDATA")
        or os.environ.get("XDG_DATA_HOME")
        or (Path.home() / ".local/share")
    )
    return Path(base) / "Cangye"


def display(url):
    if not webbrowser.open_new_tab(url):
        raise RuntimeError("未能启动默认浏览器，请指定可用的默认浏览器。")


def ticket(root):
    key = (root / "owner.key").read_text(encoding="ascii")
    port = json.loads((root / "endpoint.json").read_bytes())["port"]
    if not isinstance(port, int) or not 1 <= port <= 65535 or not key.isalnum():
        raise ValueError("无效启动信息")
    return f"http://127.0.0.1:{port}/#access={key}"


def new_file(path, content):
    tmp = path.parent / (secrets.token_hex(10) + ".tmp")
    tmp.touch(mode=0o600, exist_ok=False)
    try:
        tmp.write_text(content, encoding="ascii")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


async def serve(root, no_open):
    import uvicorn
    from cabinet.api import STATIC, create_app

    if not (STATIC / "index.html").is_file() and not no_open:
        raise RuntimeError("请先在 client 目录构建界面，或使用打包好的应用。")
    owner = secrets.token_hex(32)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        if os.name == "nt":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

        def stop():
            server.should_exit = True

        app = create_app(root, port, owner, stop)
        config = uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            log_config=None,
            log_level="error",
            access_log=False,
            proxy_headers=False,
            http="h11",
            ws="websockets-sansio",
            ws_max_size=2048,
            ws_per_message_deflate=False,
            timeout_graceful_shutdown=4,
        )
        server = uvicorn.Server(config)
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            while not server.started and not task.done():
                await asyncio.sleep(0.04)
            if task.done():
                await task
                raise RuntimeError("未能启动本机服务")
            new_file(root / "owner.key", owner)
            new_file(root / "endpoint.json", json.dumps({"port": port}))
            if not no_open:
                display(ticket(root))
            await task
        finally:
            server.should_exit = True
            if not task.done():
                await task
            for file in ("endpoint.json", "owner.key"):
                (root / file).unlink(missing_ok=True)


def main():
    if len(sys.argv) > 1 and sys.argv[1].startswith("--desk-"):
        from scripts.desk_runtime import run as run_desk
        return run_desk()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", nargs="?", choices=["serve", "mcp"], default="serve")
    parser.add_argument("--data-dir", type=Path, default=data_path())
    parser.add_argument("--library")
    parser.add_argument("--no-open", action="store_true")
    args = parser.parse_args()
    root = args.data_dir.resolve()
    if args.action == "mcp":
        from cabinet.connector import run

        if (
            not args.library
            or len(args.library) != 32
            or not all(c in "0123456789abcdef" for c in args.library)
        ):
            raise ValueError("缺少有效资料库标识")
        run(root, args.library)
        return
    from filelock import FileLock, Timeout

    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = FileLock(root / "service.lock", timeout=0)
    try:
        lock.acquire()
    except Timeout:
        if not args.no_open:
            for _ in range(100):
                try:
                    url = ticket(root)
                    display(url)
                    return
                except FileNotFoundError, ValueError:
                    time.sleep(0.1)
            raise RuntimeError("另一个藏页进程仍在启动，请稍后重试。") from None
        raise RuntimeError("该资料目录已有本机服务。") from None
    try:
        asyncio.run(serve(root, args.no_open))
    finally:
        lock.release()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    try:
        main()
    except KeyboardInterrupt:
        pass
    except Exception as error:
        if (
            getattr(sys, "frozen", False)
            and os.name == "nt"
            and "mcp" not in sys.argv
            and "--no-open" not in sys.argv
            and not any(a.startswith("--desk-") for a in sys.argv)
        ):
            import ctypes

            ctypes.windll.user32.MessageBoxW(None, str(error)[:360], "藏页 · 未能启动", 16)
        else:
            raise
