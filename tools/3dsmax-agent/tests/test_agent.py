"""Run with: python -m unittest discover tests   (no 3ds Max needed; pymxs is faked)"""
import io
import json
import os
import queue
import sys
import tempfile
import threading
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.modules.setdefault("pymxs", mock.MagicMock())
import claude_bridge  # noqa: E402
from max_agent import agent, api, link, max_tools  # noqa: E402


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


class ClaudeDesktopTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.link_file = os.path.join(self.folder, "sub", "link.json")

    def talk(self, *messages):
        out = io.BytesIO()
        claude_bridge.serve(self.link_file, io.BytesIO(b"".join(json.dumps(m).encode() + b"\n" for m in messages)), out)
        return [json.loads(line) for line in out.getvalue().splitlines()]

    def tool(self, name, **args):
        return self.talk({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                          "params": {"name": name, "arguments": args}})[0]["result"]

    def test_handshake(self):
        replies = self.talk({"id": 0, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                            {"method": "notifications/initialized"},
                            {"id": 1, "method": "tools/list"}, {"id": 2, "method": "resources/list"})
        self.assertEqual([r["id"] for r in replies], [0, 1, 2])
        self.assertEqual(len(replies[1]["result"]["tools"]), 3)
        self.assertIn("error", replies[2])

    def test_max_closed(self):
        self.assertTrue(self.tool("get_scene_info")["isError"])

    def test_calls_reach_max_and_need_the_token(self):
        server = link.Link(self.link_file)
        self.addCleanup(server.server.server_close)
        self.addCleanup(server.server.shutdown)
        image = [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AA"}}]

        def main_thread():
            for content in ("سلام", image):
                server.calls.get(timeout=5)[2].put((content, False))
        threading.Thread(target=main_thread, daemon=True).start()
        scene = self.tool("get_scene_info")["content"]
        self.assertEqual(scene[0]["text"], "سلام")
        self.assertIn("Modelling guide", scene[1]["text"])
        self.assertEqual(self.tool("capture_viewport", view="top")["content"],
                         [{"type": "image", "data": "AA", "mimeType": "image/png"}])
        with open(self.link_file) as f:
            stolen = json.load(f)
        with open(self.link_file, "w") as f:
            json.dump(dict(stolen, token="wrong"), f)
        self.assertTrue(self.tool("run_maxscript", code="x", purpose="p")["isError"])
        with self.assertRaises(queue.Empty):
            server.calls.get_nowait()

    def test_register_keeps_other_settings(self):
        path = os.path.join(self.folder, "claude_desktop_config.json")
        with open(path, "w") as f:
            json.dump({"theme": "dark", "mcpServers": {"other": {"command": "x"}}}, f)
        link.register(self.folder, "py", "bridge", "link")
        with open(path) as f:
            config = json.load(f)
        self.assertEqual(config["theme"], "dark")
        self.assertEqual(config["mcpServers"], {"other": {"command": "x"},
                                                "3ds-max": {"command": "py", "args": ["bridge", "link"]}})
        with open(path, "w") as f:
            f.write("{broken")
        with self.assertRaises(ValueError):
            link.register(self.folder, "py", "bridge", "link")
        with open(path) as f:
            self.assertEqual(f.read(), "{broken")


if __name__ == "__main__":
    unittest.main()
