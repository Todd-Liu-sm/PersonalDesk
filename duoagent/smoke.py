"""在临时仓库执行一次合成修复，显式启用时才会计费。"""

import argparse
import tempfile
from pathlib import Path

import billing
import native
import workspace as w
from providers import CONFIG, authorize


def run(mode, offline=False):
    via = "pro" if mode == "pro" else "flash"
    route = CONFIG["routes"][via]
    if route["base"] != billing.BASE or route["model"] != "deepseek-v4-" + via:
        raise ValueError("合成题仅对照官方 Flash 和 Pro")
    spec = {
        "task": "修复 ceil_div，令正负整数相除均向上取整，支持大整数。按顺序读源码、编辑、运行指定测试，成功后简短答复。",
        "via": "flash",
        "edit": ["maths.py"],
        "read": [],
        "tests": ["test_maths.py"],
        "rounds": 6,
        "limit": 256,
    }
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp).resolve()
        (root / "maths.py").write_bytes(b"def ceil_div(a, b):\n    return a // b\n")
        (root / "test_maths.py").write_bytes(b"""import unittest
from maths import ceil_div

class Ceil(unittest.TestCase):
    def test_values(self):
        for a, b, want in [(3, 2, 2), (-5, 2, -2), (5, -2, -2), (-5, -2, 3),
                           (0, 1, 0), (10**80 + 1, 2, 5*10**79 + 1)]:
            self.assertEqual(ceil_div(a, b), want)
        with self.assertRaises(ZeroDivisionError):
            ceil_div(1, 0)
""")
        w.git(root, "init", "-q")
        w.git(root, "add", "maths.py", "test_maths.py")
        w.git(
            root,
            "-c",
            "user.name=DuoTest",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "-qm",
            "synthetic",
        )
        if offline:
            tests = spec["tests"]
            files = w.snapshot(root, ["maths.py", *tests])
            image = w.local_image()
            if w.verify(files, tests, image)[0]:
                raise ValueError("测试未捕获初始错误")
            files["maths.py"] = "def ceil_div(a, b):\n    return -((-a) // b)\n"
            if not w.verify(files, tests, image)[0]:
                raise ValueError("参考实现未通过")
            print("合成题离线校验通过")
            return
        with billing.audit(authorize(route)):
            if mode == "native":
                result = native.execute(root, spec, "flash-native", 6, 1536, 80000)
            else:
                rounds, limit = (1, 1024) if via == "pro" else (2, 256)
                spec.update(via=via, rounds=rounds, limit=limit, task=spec["task"].split("。")[0])
                result = w.propose(root, spec, via, rounds, rounds * limit)
            print(
                result["status"],
                [(r["result"], r.get("tools"), r["seconds"]) for r in result["attempts"]],
            )
            if result["status"] == "review":
                print(
                    (w.location(root, result["job"]) / "review.patch").read_text(encoding="utf8")[:1200]
                )
        if result["status"] != "review":
            raise ValueError("合成验收未通过")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-synthetic", action="store_true")
    parser.add_argument("--mode", choices=("native", "patch", "pro"))
    args = parser.parse_args()
    if args.live_synthetic and not args.mode:
        parser.error("真实调用须指定模式")
    run(args.mode, offline=not args.live_synthetic)
