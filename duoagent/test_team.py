"""临时 Git 仓库与合成回复。独立任务及合并均调用现有隔离验证器。"""

import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import team
import workspace as w


class Team(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.emit = self.enterContext(patch.object(team, "emit"))
        self.judge = self.enterContext(patch.object(team.strategy, "judge"))
        self.enterContext(patch.object(team.quota, "preflight"))
        self.enterContext(
            patch.object(
                team.auto,
                "recommend",
                return_value={"via": "doubao-cli", "role": "code", "variant": "base"},
            )
        )
        self.gate = threading.Barrier(2)
        self.send = self.enterContext(patch.object(team.auto, "dispatch", side_effect=self.reply))
        self.tasks = []
        for n in (1, 2):
            name = f"n{n}"
            (self.root / f"{name}.py").write_text("v = 0\n")
            (self.root / f"test_{name}.py").write_text(
                f"import unittest, {name}\nclass Test(unittest.TestCase):\n"
                f"    def test_value(self): self.assertEqual({name}.v, {n})\n"
            )
            self.tasks.append(
                {
                    "task": f"assign {n}",
                    "edit": [f"{name}.py"],
                    "read": [],
                    "tests": [f"test_{name}.py"],
                    "limit": 256,
                }
            )
        (self.root / "test_both.py").write_text(
            "import unittest, n1, n2\nclass Joint(unittest.TestCase):\n"
            "    def test_sum(self): self.assertEqual(n1.v+n2.v,3)\n"
        )
        w.git(self.root, "init", "-q")
        w.git(self.root, "add", ".")
        w.git(
            self.root,
            "-c",
            "user.name=Test",
            "-c",
            "user.email=team@example.invalid",
            "commit",
            "-qm",
            "sample",
        )
        self.spec = {"tasks": self.tasks, "tests": ["test_both.py"]}

    def reply(self, body, member, limit, view):
        self.gate.wait(timeout=10)
        n = 1 if "assign 1" in body else 2
        self.assertNotIn(f"test_n{3 - n}.py", body)
        self.assertNotIn("test_both.py", body)
        return {"status": "ok", "ticket": n, "output": json.dumps({f"n{n}.py": f"v = {n}\n"})}

    def propose(self):
        return team.propose(self.root, self.spec, ["doubao-cli"], 2, 512)

    def test_scope(self):
        for field, files in (("edit", ["N1.py"]), ("read", ["n1.py"]), ("tests", ["n1.py"])):
            with self.subTest(field=field), self.assertRaises(ValueError):
                team.scope({"tasks": [self.tasks[0], dict(self.tasks[1], **{field: files})]})
        with self.assertRaises(ValueError):
            team.plan(self.root, self.spec, ["flash"])
        with self.assertRaises(ValueError):
            team.propose(self.root, self.spec, ["doubao-cli"], 2, 511)
        with patch.object(w, "local_image", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            self.propose()
        self.send.assert_not_called()
        self.assertFalse((self.root / ".local").exists())

    def test_joint_failure(self):
        with (
            patch.object(w, "local_image", return_value="stub"),
            patch.object(
                w, "verify", side_effect=lambda files, tests, image: (len(tests) == 1, "stub")
            ),
        ):
            state = self.propose()
        self.assertEqual(state["status"], "failed")
        self.assertNotIn("approval", state)
        self.assertFalse(w.git(self.root, "diff", "HEAD"))

    def test_team(self):
        base = w.head(self.root)
        state = self.propose()
        self.assertEqual(state["status"], "review")
        self.assertFalse(w.git(self.root, "diff", "HEAD"))
        job = state["job"]
        folder = w.location(self.root, job)
        self.assertEqual(len(list(folder.glob("worker-*.patch"))), 2)
        self.assertIn("test_sum", (folder / "joint.txt").read_text())
        with self.assertRaises(ValueError):
            team.apply(self.root, job, "wrong")
        self.assertEqual(team.apply(self.root, job, state["approval"])["status"], "applied")
        for n in (1, 2):
            self.assertEqual((self.root / f"n{n}.py").read_text(), f"v = {n}\n")
        self.assertEqual(w.head(self.root), base)
        self.assertEqual(self.send.call_count, 2)
        self.judge.assert_not_called()

    def test_assemble(self):
        with (
            patch.object(w, "local_image", return_value="stub"),
            patch.object(w, "verify", return_value=(True, "ok")),
        ):
            first = self.propose()["job"]
            second = self.propose()["job"]
            combined = team.assemble(self.root, [first, second])
            self.assertEqual(combined["status"], "review")
            self.assertEqual(self.send.call_count, 4)
            (w.location(self.root, first) / "worker-1.patch").write_bytes(b"changed")
            with self.assertRaises(ValueError):
                team.assemble(self.root, [first, second])
