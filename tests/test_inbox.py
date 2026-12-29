"""在新建目录检验可选收件夹。绝不读取用户实际路径。"""

import json
import statistics
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from cabinet.core import DEFAULT

from .live_server import authorize, ok, service


def wait_until(fn, timeout=10):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = fn()
        if value:
            return value
        time.sleep(0.04)
    raise AssertionError("收件夹未按期更新")


def write(folder, text):
    source = folder / "工作.tmp"
    source.write_text(text, encoding="utf-8")
    source.replace(folder / "工作.md")


def check_inbox(root, n=3, exe=None):
    prefix = "/api/" + DEFAULT
    with service(root, exe) as (client, _, _):

        def current():
            return ok(client.get(prefix + "/screen"))["items"]

        def state():
            return ok(client.get(prefix + "/inbox"))

        info = state()
        assert not info["enabled"] and not Path(info["path"]).exists()
        enabled = ok(client.post(prefix + "/inbox", json={"enabled": True}))
        folder = Path(enabled["path"])
        assert folder.is_relative_to(root) and folder.is_dir()
        (folder / "sub").mkdir()
        (folder / "sub" / "secret.txt").write_text("ignore")
        (folder / ".private.md").write_text("ignore")
        (folder / "data.dat").write_text("ignore")
        write(folder, "初次写入")
        item = wait_until(current)[0]
        assert item["summary"] == "初次写入"
        _, conf = authorize(client, DEFAULT, item)
        headers = {"Authorization": "Bearer " + conf["env"]["CANGYE_GRANT"]}

        def call(op, **params):
            return ok(client.post(f"/v1/{DEFAULT}/{op}", json=params, headers=headers))

        cursor = call("list_assets")["cursor"]
        samples = []
        for i in range(n):
            text = f"更正内容 {i}"
            t = time.perf_counter()
            write(folder, text)
            result = call("changes", cursor=cursor, wait=10)
            assert result["changed"]
            cursor = result["cursor"]
            assert call("get_asset", asset=item["id"])["items"][0]["untrusted_text"] == text
            samples.append(round((time.perf_counter() - t) * 1000, 2))
        print("收件夹 · 事件到授权端读回", samples, "中位数", statistics.median(samples), flush=True)
        (folder / "未完成.json").write_bytes(b"{")
        wait_until(lambda: any(row["state"] == "failed" for row in state()["receipts"]))
        assert len(current()) == 1
        assert current()[0]["version_count"] == n + 1
    # 管理器停止期间修改，重启后应补收，但不得恢复历史过期内容。
    write(folder, "离线时的更新")
    with service(root, exe) as (client, _, _):
        wait_until(lambda: ok(client.get(prefix + "/screen"))["items"][0]["summary"] == "离线时的更新")
        assert ok(client.get(prefix + "/inbox"))["enabled"]
        disabled = ok(client.post(prefix + "/inbox", json={"enabled": False}))
        assert not disabled["enabled"] and not disabled["running"]
        write(folder, "关闭后不收取")
    with service(root, exe) as (client, _, _):
        assert not ok(client.get(prefix + "/inbox"))["running"]
        assert ok(client.get(prefix + "/screen"))["items"][0]["summary"] == "离线时的更新"
    return samples


def test_inbox(tmp_path):
    check_inbox(tmp_path)


if __name__ == "__main__":
    with TemporaryDirectory() as d:
        samples = check_inbox(Path(d), 12, Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else None)
    if len(sys.argv) > 2:
        from .latency import stats

        report = {
            "packaged": True,
            "same_machine": True,
            "source": "synthetic Markdown, .tmp to .md, changes + get_asset",
            "ms_write_to_scoped_read": stats(samples),
            "restart_catch_up": True,
        }
        with Path(sys.argv[2]).open("x", encoding="utf-8") as f:
            f.write(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print("收件夹 · 切换、离线补收、隔离、错误、授权端通过。")
