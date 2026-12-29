"""验证内存读数归属与脱敏，不启动系统查询。"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import control
import footprint


def process(number, parent, name, tag="other", born=None):
    return {
        "id": number,
        "parent": parent,
        "app": name + ".exe",
        "born": number if born is None else born,
        "tag": tag,
        "ws": 1024**2,
        "commit": 3 * 1024**2,
        "private": "敏感资料",
    }


class Footprint(unittest.TestCase):
    def test_proxy_and_worker(self):
        rows = footprint.summarize(
            [process(1, 0, "codex"), process(2, 1, "duo-mcp", "proxy"), process(3, 2, "node", "mcp")]
        )
        self.assertEqual(rows[0]["mb"], 3)
        self.assertIn("按需入口 1 个", rows[0]["detail"])
        self.assertIn("MCP 1 个", rows[0]["detail"])

    def test_shared_policy_and_stale_status(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(control, "MCP_ROOT", Path(folder)),
            patch.object(control, "_running", return_value={1, 2}),
        ):
            root = Path(folder)
            (root / "memory.json").write_text('{"Idle":90}')
            status = root / "status"
            status.mkdir()
            for pid, client in enumerate(("codex", "test", "dsh"), 1):
                (status / f"{pid}.json").write_text(
                    json.dumps(
                        {
                            "pid": pid,
                            "client": client,
                            "worker": 9,
                            "status": "session",
                            "name": "memory",
                        }
                    )
                )
            self.assertEqual(
                control.services()["items"],
                [{"name": "memory", "seconds": 90, "clients": ["codex"], "live": 1, "held": 1}],
            )
            for name, seconds in [("memory", True), ("memory", 1), ("../other", 30), ("fetch", 90)]:
                with self.assertRaises(ValueError):
                    control.idle({"name": name, "seconds": seconds})
            control.idle({"name": "memory", "seconds": 30})
            self.assertEqual(control.services()["items"][0]["seconds"], 30)

    def test_service_ownership_and_privacy(self):
        rows = footprint.summarize(
            [
                process(1, 0, "chatgpt"),
                process(2, 1, "codex"),
                process(3, 2, "cmd"),
                process(4, 3, "node", "launcher"),
                process(5, 4, "node", "mcp"),
                process(6, 2, "python", "cangye"),
                process(7, 2, "python", "desk"),
                process(8, 7, "magpie"),
                process(9, 8, "magpie-bun"),
            ]
        )
        self.assertEqual([r["count"] for r in rows], [5, 3, 1])
        self.assertEqual(rows[1]["name"], "DuoAgent")
        self.assertEqual(rows[0]["mb"], 5)
        self.assertEqual(rows[0]["commit"], 15)
        self.assertIn("npx 1 个", rows[0]["detail"])
        self.assertNotIn("敏感", str(rows))

    def test_reused_parent_id_and_unknown_apps(self):
        rows = footprint.summarize(
            [
                process(1, 0, "codex", born=4),
                process(2, 1, "node", "mcp"),
                process(3, 0, "unknown"),
                process(4, 4, "cmd"),
            ]
        )
        self.assertEqual(len(rows), 2)
        self.assertEqual(sum(r["mb"] for r in rows), 2)
        self.assertIn("MCP · 未定位宿主", {r["name"] for r in rows})
