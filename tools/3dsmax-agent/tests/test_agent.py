"""Run with: python -m unittest discover tests   (no 3ds Max needed; pymxs is faked)"""
import io
import json
import os
import sys
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.modules.setdefault("pymxs", mock.MagicMock())
from max_agent import agent, api, max_tools  # noqa: E402


def reply(stop, *content):
    return {"stop_reason": stop, "content": list(content), "usage": {"input_tokens": 1000, "output_tokens": 100}}


def call(id_, name="run_maxscript", **args):
    return {"type": "tool_use", "id": id_, "name": name, "input": args}


class AgentTest(unittest.TestCase):
    def setUp(self):
        self.events, self.ran = [], []

        def run_tool(name, args):
            self.ran.append((name, args))
            if args.get("code") == "bad":
                raise RuntimeError("boom")
            return "ok", False

        self.agent = agent.Agent(run_tool, lambda k, t: self.events.append((k, t)))
        self.agent.ask("a chair")

    def test_full_turn(self):
        thinking = {"type": "thinking", "thinking": "", "signature": "s"}
        first = reply("tool_use", thinking, call("1", purpose="p", code="x"), call("2", purpose="q", code="bad"))
        self.assertTrue(self.agent.handle(first))
        results = self.agent.messages[-1]["content"]
        self.assertEqual([(r["tool_use_id"], r["is_error"]) for r in results], [("1", False), ("2", True)])
        self.assertIn("boom", results[1]["content"])
        self.assertEqual(self.agent.messages[1]["content"][0], thinking)
        self.assertFalse(self.agent.handle(reply("end_turn", {"type": "text", "text": "done"})))
        self.assertEqual(self.events[-1], ("agent", "done"))
        self.assertAlmostEqual(self.agent.cost, 2 * (1000 * 4 + 100 * 20) / 1e6)
        self.assertEqual(json.loads(self.agent.request_body())["messages"], self.agent.messages)

    def test_truncated_or_invalid_calls_do_not_run(self):
        self.assertTrue(self.agent.handle(reply("max_tokens", call("1", purpose="p", code="x"))))
        self.assertTrue(self.agent.handle(reply("tool_use", call("2", purpose="p"))))
        self.assertEqual(self.ran, [])
        self.assertTrue(self.agent.messages[-1]["content"][0]["is_error"])

    def test_step_limit_leaves_a_resumable_history(self):
        self.agent.steps = agent.MAX_STEPS - 1
        self.assertFalse(self.agent.handle(reply("tool_use", call("1", purpose="p", code="x"))))
        self.assertEqual(self.agent.messages[-1]["role"], "user")


class ApiTest(unittest.TestCase):
    def error(self, status, headers=None):
        return urllib.error.HTTPError(api.URL, status, "", headers or {}, io.BytesIO(b'{"error":{"message":"why"}}'))

    def test_retries_overload_then_succeeds(self):
        opener = mock.Mock(side_effect=[self.error(529), self.error(429, {"retry-after": "7"}), io.BytesIO(b'{"a":1}')])
        sleeps = []
        self.assertEqual(api.send("k", b"{}", opener, sleeps.append), {"a": 1})
        self.assertEqual(sleeps, [2, 7])

    def test_bad_key_is_not_retried(self):
        opener = mock.Mock(side_effect=[self.error(401)])
        with self.assertRaisesRegex(api.ApiError, "why"):
            api.send("k", b"{}", opener, None)


class ToolsTest(unittest.TestCase):
    def test_blocklist(self):
        for code in ("resetMaxFile #noPrompt", 'deletefile "x"', "max file open", 'dotNetClass "a"', 'include "x.ms"'):
            self.assertTrue(max_tools.BLOCKED.search(code), code)
        for code in ("b = ChamferBox()", "delete obj", "-- include legs", "maxOps.cloneNodes b", "max select all"):
            self.assertFalse(max_tools.BLOCKED.search(code), code)

    def test_orbit_axes_are_right_handed(self):
        for az, el in ((0, 0), (35, 25), (200, -60)):
            r, u, b = max_tools.orbit_axes(az, el)
            cross = (r[1] * u[2] - r[2] * u[1], r[2] * u[0] - r[0] * u[2], r[0] * u[1] - r[1] * u[0])
            for got, want in zip(cross, b):
                self.assertAlmostEqual(got, want)
            self.assertGreater(u[2], 0)


if __name__ == "__main__":
    unittest.main()
