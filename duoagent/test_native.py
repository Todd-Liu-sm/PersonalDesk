"""真实 Docker、OpenCode 与合成模型的断点验收。"""

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

import native
import test_workspace
import workspace as w


def call(tool, **args):
    fn = {"name": tool, "arguments": json.dumps(args)}
    return {
        "finish_reason": "tool_calls",
        "message": {"tool_calls": [{"type": "function", "id": "call_" + tool, "function": fn}]},
    }


class Native(unittest.TestCase):
    setUp = test_workspace.Workspace.setUp

    def test_tools_and_resume(self):
        spec = dict(self.spec, rounds=7)
        path = "/job/maths.py"
        actions = [
            call("read", filePath=path),
            call("edit", filePath=path, oldString="return n", newString="return abs(n)*2"),
            call("run_tests"),
            call("read", filePath=path),
            call("edit", filePath=path, oldString="abs(n)*2", newString="n*2"),
            call("run_tests"),
            {"finish_reason": "stop", "message": {"content": "已修复"}},
        ]
        seen = []

        def mock(messages, tools):
            self.assertIn("run_tests", [t["function"]["name"] for t in tools])
            self.assertNotIn('"name": "bash"', json.dumps([messages, tools]))
            self.assertFalse(any(m["role"] == "system" for m in messages))
            seen.append(messages[-1]["content"])
            return {"choices": [actions[len(seen) - 1]]}

        def run(spec, **kwargs):
            return native.execute(self.root, spec, "flash-native", 7, 1792, 0, mock, **kwargs)

        state = run(spec, steps=3)
        self.assertEqual(state["status"], "paused")
        self.assertIn("AssertionError", state["progress"])
        self.assertEqual(len(state["attempts"]), 3)
        job = state["job"]
        with self.assertRaises(ValueError):
            run(dict(spec, task="不同任务"), resume=job)
        state = run(spec, resume=job)
        self.assertIn("AssertionError", seen[3])
        self.assertIn("abs(n)*2", seen[4])
        self.assertIn("OK", seen[-1])
        self.assertEqual(state["status"], "review")
        self.assertEqual(sum(r["requests"] for r in state["attempts"]), 0)
        self.assertEqual(len(state["attempts"]), 7)
        self.assertEqual(state["reserved_micro_cny"], 0)
        self.assertEqual(self.code.read_text(), "def double(n): return n\n")
        with self.assertRaises(ValueError):
            run(spec, resume=job)
        self.assertEqual(w.integrate(self.root, job, state["approval"])["status"], "applied")
        self.assertIn("n*2", self.code.read_text())

    def test_restricted_tools(self):
        for choice in [
            call("read", filePath="/tmp/opencode.json"),
            call("edit", filePath="/job/test_maths.py"),
            call("write", filePath="/job/../maths.py"),
            call("bash", command=native.TEST + " && echo hi"),
            call("bash", command=native.TEST, workdir="/tmp"),
            call("run_tests", command=native.TEST),
            call("bash", command=native.TEST),
            call("task", prompt="继续派单"),
        ]:
            with self.assertRaises(ValueError):
                native.check_answer(choice, self.spec)
        with self.assertRaises(ValueError):
            native.check_files({"test_maths.py": "x"}, self.spec, {"test_maths.py": "y"})

    def test_money(self):
        self.assertEqual(native.estimate({"prompt_tokens": 200, "completion_tokens": 30}), 640)
        self.assertIsNone(native.estimate({"prompt_tokens": 200}))
        with (
            patch.object(native, "authorize", return_value=native.CONFIG["routes"]["flash"]),
            patch.object(native, "request_model") as send,
        ):
            with self.assertRaisesRegex(ValueError, "剩余额度"):
                native.execute(self.root, self.spec, "flash-native", 2, 512, 1)
            send.assert_not_called()

    def test_local_http_and_accounting(self):
        requests = []
        choices = [
            call("read", filePath="/job/maths.py"),
            call("edit", filePath="/job/maths.py", oldString="return n", newString="return 2*n"),
            {"finish_reason": "stop", "message": {"content": "完成"}},
        ]

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                requests.append(data)
                body = {
                    "choices": [choices[len(requests) - 1]],
                    "usage": {"prompt_tokens": 1500, "completion_tokens": 45},
                }
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(body).encode())

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            route = dict(
                native.CONFIG["routes"]["flash"],
                key="synthetic-only",
                base=f"http://127.0.0.1:{server.server_port}/v1",
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with (
                    patch.object(native, "authorize", return_value=route),
                    patch("billing.reserve"),
                    patch("billing.settle"),
                ):
                    result = native.execute(
                        self.root, dict(self.spec, rounds=3), "flash-native", 3, 768, 1000000
                    )
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(result["status"], "review")
        self.assertEqual(result["reserved_micro_cny"], 10080)
        self.assertEqual(len(requests), 3)
        for body in requests:
            self.assertEqual(body["max_tokens"], 256)
            self.assertNotIn("synthetic-only", json.dumps(body))
            self.assertEqual(body["thinking"]["type"], "disabled")
            self.assertTrue(body["tools"])
        self.assertEqual(
            [m["role"] for m in requests[-1]["messages"]],
            ["user", "assistant", "tool", "assistant", "tool"],
        )

    def test_uncertain_charge_is_not_replayed(self):
        with (
            patch.object(native, "authorize", return_value=native.CONFIG["routes"]["flash"]),
            patch.object(native, "request_model", side_effect=TimeoutError) as send,
        ):

            def run(job=None):
                return native.execute(self.root, self.spec, "flash-native", 2, 512, 1000000, resume=job)

            with self.assertRaises(TimeoutError):
                run()
            state = json.loads(next(self.root.glob(".local/duoagent/*/state.json")).read_bytes())
            self.assertEqual(state["attempts"][0]["result"], "pending")
            self.assertGreater(state["reserved_micro_cny"], 0)
            with self.assertRaisesRegex(ValueError, "禁止自动重放"):
                run(state["job"])
            self.assertEqual(send.call_count, 1)
