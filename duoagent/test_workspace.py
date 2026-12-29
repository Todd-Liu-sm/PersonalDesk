"""使用合成的 Git 项目跑离线工作树验收。"""

import json
import tempfile
import unittest
from pathlib import Path

import workspace as w


class Workspace(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.code = self.root / "maths.py"
        self.code.write_bytes(b"def double(n): return n\n")
        (self.root / "test_maths.py").write_bytes(b"""import unittest
from maths import double
class TestMath(unittest.TestCase):
    def test_signed(self):
        for n in [0, 3, -7]:
            self.assertEqual(double(n), n*2)
""")
        w.git(self.root, "init", "-q")
        w.git(self.root, "add", "maths.py", "test_maths.py")
        w.git(
            self.root,
            "-c",
            "user.name=DuoTest",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "-qm",
            "sample",
        )
        self.spec = {
            "task": "整数翻倍",
            "via": "flash",
            "edit": ["maths.py"],
            "tests": ["test_maths.py"],
            "read": [],
            "rounds": 2,
            "limit": 256,
        }

    def test_repair_and_merge(self):
        def reply(messages):
            body = str(messages)
            expr = "n*2" if "AssertionError" in body else "abs(n)*2"
            return json.dumps({"maths.py": "def double(n): return " + expr + "\n"})

        state = w.propose(self.root, self.spec, "flash", 2, 512, reply)
        self.assertEqual([x["result"] for x in state["attempts"]], ["fail", "pass"])
        self.assertEqual(self.code.read_text(), "def double(n): return n\n")
        job = state["job"]
        with self.assertRaises(ValueError):
            w.integrate(self.root, job, "unreviewed")
        original = self.code.read_bytes()
        self.code.write_bytes(b"# concurrent change\n")
        with self.assertRaises(ValueError):
            w.integrate(self.root, job, state["approval"])
        self.assertEqual(self.code.read_bytes(), b"# concurrent change\n")
        self.code.write_bytes(original)
        self.assertEqual(w.integrate(self.root, job, state["approval"])["status"], "applied")
        self.assertIn("n*2", self.code.read_text())

    def test_scope_and_budget(self):
        for bad in ("../maths.py", "test_maths.py", "TEST_MATHS.py", "C:/maths.py"):
            with self.assertRaises(ValueError):
                w.validate({**self.spec, "edit": [bad]})
        with self.assertRaises(ValueError):
            w.propose(self.root, self.spec, "flash", 2, 511)
        self.assertFalse((self.root / ".local").exists())

    def test_readonly(self):
        with self.assertRaisesRegex(ValueError, "越权"):
            w.propose(self.root, self.spec, "flash", 2, 512, lambda _: '{"test_maths.py":"pass"}')
        self.assertFalse(w.git(self.root, "diff", "HEAD"))


if __name__ == "__main__":
    unittest.main()
