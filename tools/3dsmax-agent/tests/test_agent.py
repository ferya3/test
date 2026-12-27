"""Run with: python -m unittest discover tests   (no 3ds Max needed; pymxs is faked)"""
import io
import json
import math
import os
import queue
import sys
import tempfile
import threading
import unittest
import urllib.error
import zipfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class SwallowingUndo(object):
    """Like the real pymxs.undo: rolls back, and hides the exception."""

    def __init__(self, *_):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return True


fake_max = mock.MagicMock(undo=SwallowingUndo)
sys.modules["pymxs"] = fake_max
import claude_bridge  # noqa: E402
from max_agent import agent, api, link, max_tools, quality  # noqa: E402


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


def sse(*events):
    return io.BytesIO(b"".join(b"event: x\ndata: " + json.dumps(e).encode() + b"\n\n" for e in events))


START = {"type": "message_start", "message": {"content": [], "usage": {"input_tokens": 5, "output_tokens": 1}}}
STOP = {"type": "message_stop"}


class ApiTest(unittest.TestCase):
    def error(self, status, headers=None):
        return urllib.error.HTTPError(api.URL, status, "", headers or {}, io.BytesIO(b'{"error":{"message":"why"}}'))

    def test_stream_is_rebuilt(self):
        def delta(i, **d):
            return {"type": "content_block_delta", "index": i, "delta": d}
        stream = sse(
            START,
            {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": ""}},
            delta(0, type="signature_delta", signature="sig"),
            {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}},
            delta(1, type="text_delta", text="سل"), delta(1, type="text_delta", text="ام"),
            {"type": "ping"},
            {"type": "content_block_start", "index": 2,
             "content_block": {"type": "tool_use", "id": "t", "name": "n", "input": {}}},
            delta(2, type="input_json_delta", partial_json='{"a"'), delta(2, type="input_json_delta", partial_json=": 1}"),
            {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 9}}, STOP)
        message = api.send("k", b"{}", lambda *a, **k: stream, None)
        self.assertEqual(message["content"], [{"type": "thinking", "thinking": "", "signature": "sig"},
                                              {"type": "text", "text": "سلام"},
                                              {"type": "tool_use", "id": "t", "name": "n", "input": {"a": 1}}])
        self.assertEqual((message["stop_reason"], message["usage"]), ("tool_use", {"input_tokens": 5, "output_tokens": 9}))

    def test_retries_overload_and_cut_streams(self):
        opener = mock.Mock(side_effect=[self.error(529), self.error(429, {"retry-after": "7"}), sse(START), sse(START, STOP)])
        sleeps = []
        self.assertEqual(api.send("k", b"{}", opener, sleeps.append)["content"], [])
        self.assertEqual(sleeps, [2, 7, 8])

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

    def test_script_errors_are_not_lost_in_the_undo_block(self):
        with mock.patch.object(max_tools.rt, "execute", side_effect=RuntimeError("Unknown property")):
            content, is_error = max_tools.run("run_maxscript", {"code": "x", "purpose": "p"})
        self.assertTrue(is_error)
        self.assertIn("Unknown property", content)
        self.assertIn("rolled back", content)

    def test_render_calls_are_blocked_but_not_render_words(self):
        for code in ("render()", "render camera:c vfb:off"):
            self.assertTrue(max_tools.BLOCKED.search(code), code)
        for code in ("renderers.current = Corona()", "renderMap t size:[9,9]", "obj.renderable = true"):
            self.assertFalse(max_tools.BLOCKED.search(code), code)

    def test_corona_never_renders_without_a_limit(self):
        class Corona(object):
            __slots__ = ("progressive_timeLimit",)
            progressive_passLimit = property(lambda self: 0)
        action = mock.Mock()
        with mock.patch.object(max_tools.rt, "classOf", return_value="CoronaRenderer"), \
                mock.patch.object(max_tools.rt.renderers, "current", Corona()):
            settings, required = max_tools._render_limits(True)
            with self.assertRaises(max_tools.ToolError):
                max_tools._with_settings(settings, required, action)
        action.assert_not_called()

    def test_camera_frames_the_whole_box(self):
        low, high, fov = (-20, -30, 0), (60, 10, 90), 25.0
        for angles in ((0, 0), (35, 15), (200, -60), (90, 80)):
            axes = max_tools.orbit_axes(*angles)
            eye = max_tools.camera_position(low, high, axes, fov)
            reach = 0
            for corner in ((x, y, z) for x in (-20, 60) for y in (-30, 10) for z in (0, 90)):
                right, up, back = [sum((c - e) * a for c, e, a in zip(corner, eye, axis)) for axis in axes]
                self.assertLess(back, 0)
                reach = max(reach, max(abs(right), abs(up)) / -back / math.tan(math.radians(fov / 2)))
            self.assertAlmostEqual(reach, 0.9)

    def test_maxscript_templates_are_balanced(self):
        fill = dict.fromkeys(("helpers", "view", "nodes", "path", "edges", "fov", "axes", "position", "output", "max", "fbx"), "")
        for template in (max_tools.CAPTURE, max_tools.RENDER, max_tools.MEASURE, max_tools.SAVE_MAX, max_tools.SAVE_FBX):
            text = template % dict(fill, helpers=max_tools.SAVE_SMALL, size=1, year=1)
            self.assertEqual(text.count("("), text.count(")"))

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
        self.assertEqual(len(replies[1]["result"]["tools"]), len(agent.TOOLS))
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


def part(**changes):
    p = dict(name="Table_Top", kind="geometry", **{"class": "Editable_Poly"})
    p.update(min=[-600, -400, 700], max=[600, 400, 740], faces=9000, open_edges=0, isolated_vertices=0,
             zero_area_faces=0, polygons=4500, ngons=0, uv=1, scale=[1, 1, 1], aligned=True, modifiers=0,
             grouped=False, hidden=False, materials=[("Oak", "CoronaPhysicalMtl")], missing_textures=[])
    p.update(changes)
    return p


def scene(*parts, **changes):
    return dict(dict(parts=list(parts), extras=[], cm=10.0, millimetres=True), **changes)


LEG = dict(name="Table_Leg", min=[-20, -20, 0], max=[20, 20, 700])


class QualityTest(unittest.TestCase):
    def test_clean_model_passes(self):
        report = quality.review(scene(part(), part(**LEG)))
        self.assertEqual((report["ready"], report["errors"], report["warnings"]), (True, [], []))
        self.assertEqual(report["summary"]["size_cm"], [120.0, 80.0, 74.0])

    def test_each_defect_blocks_export(self):
        for change in (dict(name="Box001"), dict(name="میز"), dict(kind="shape"), dict(materials=[]), dict(uv=0),
                       dict(materials=[("Material #25", "VRayMtl")]), dict(missing_textures=["a.jpg"]), dict(faces=0),
                       dict(isolated_vertices=1), dict(zero_area_faces=2), dict(scale=[1, 1, 1.2]), dict(grouped=True),
                       dict(hidden=True)):
            self.assertEqual(len(quality.review(scene(part(**change), part(**LEG)))["errors"]), 1, change)
        self.assertEqual(len(quality.review(scene(part(), part(name="Copy")))["errors"]), 1)
        self.assertEqual(len(quality.review(scene(part(), part(**dict(LEG, name="table_top"))))["errors"]), 1)
        self.assertFalse(quality.review(scene())["ready"])

    def test_warnings(self):
        def warned(*parts, **changes):
            return len(quality.review(scene(*parts, **changes))["warnings"])
        for change in (dict(open_edges=3), dict(ngons=900), dict(polygons=-1), dict(aligned=False), dict(zero_area_faces=-1),
                       dict(materials=[("Oak", "PhysicalMaterial")])):
            self.assertGreaterEqual(warned(part(**change), part(**LEG)), 1, change)
        self.assertEqual(warned(part(), part(**LEG), millimetres=False, extras=["Camera001"]), 2)
        self.assertEqual(warned(part()), 1)  # floats above the ground


class ExportTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = folder.name
        for name in ("TEXTURES", "RENDERS", "EXPORTS"):
            path = os.path.join(self.dir, name)
            os.makedirs(path)
            self.patch(max_tools, name, path)
        self.scene = scene(part(), part(**LEG))
        self.patch(max_tools.rt, "maxVersion", lambda: [29000])
        self.patch(max_tools, "_collect", lambda: self.scene)
        self.patch(max_tools, "_model_nodes", lambda: ["node"])
        self.patch(max_tools, "_mxs_nodes", lambda nodes: "NODES")
        self.patch(max_tools, "_textures_of", lambda node: ["Z:\\gone\\oak.jpg".replace("\\", "/")])
        self.patch(max_tools, "_execute", self.save)
        open(os.path.join(max_tools.TEXTURES, "oak.jpg"), "w").close()
        for i in "123":
            open(os.path.join(max_tools.RENDERS, "p%s.jpg" % i), "w").close()
        self.args = {"file_name": "Oak table", "previews": ["p1", "p2.jpg", "p3"], "description": "میز"}

    def patch(self, target, name, value):
        patcher = mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def save(self, code):
        for quoted in code.split('"')[1::2]:
            if quoted.endswith((".max", ".fbx")):
                open(quoted, "w").close()
        return "ok"

    def test_package(self):
        for expected in ("Oak_table", "Oak_table_v2"):  # never overwrites an earlier export
            result, is_error = max_tools.run("export_package", self.args)
            self.assertFalse(is_error, result)
            folder = json.loads(result)["folder"]
            self.assertEqual(json.loads(result)["max_file_version"], 2024)
            self.assertIn("open 3ds Max 2024", result)
            self.assertEqual(os.path.basename(folder), expected)
        with zipfile.ZipFile(os.path.join(folder, "Oak_table.zip")) as z:
            self.assertEqual(sorted(z.namelist()), ["Oak_table.fbx", "Oak_table.max", "oak.jpg"])
        self.assertTrue(os.path.exists(os.path.join(folder, "preview_3.jpg")))

    def test_lower_version_updates_the_zip(self):
        max_tools.run("export_package", self.args)
        folder = json.loads(max_tools.run("export_package", self.args)[0])["folder"]

        def resave(code):
            self.assertIn("saveAsVersion:2021", code)
            with open(os.path.join(folder, "Oak_table_lower.max"), "w") as f:
                f.write("2021")
        with mock.patch.object(max_tools, "_execute", resave), \
                mock.patch.object(max_tools.rt, "maxVersion", lambda: [26000]):
            self.assertEqual(max_tools.lower_version(folder), 2021)
        with zipfile.ZipFile(os.path.join(folder, "Oak_table.zip")) as z:
            self.assertEqual(z.read("Oak_table.max"), b"2021")
            self.assertEqual(len(z.namelist()), 3)
        with self.assertRaises(max_tools.ToolError):
            max_tools.lower_version(self.dir)

    def test_refuses_defects_and_missing_previews(self):
        self.assertTrue(max_tools.run("export_package", dict(self.args, previews=["p1", "p2", "nope"]))[1])
        self.assertTrue(max_tools.run("export_package", dict(self.args, previews=["p1", "p1", "p2"]))[1])
        self.scene = scene(part(uv=0))
        self.assertTrue(max_tools.run("export_package", self.args)[1])
        self.assertEqual(os.listdir(max_tools.EXPORTS), [])


class InputTest(unittest.TestCase):
    def test_validation(self):
        schemas = {t["name"]: t["input_schema"] for t in agent.TOOLS}
        good = [("capture_viewport", {"view": "top", "wireframe": True}), ("render_image", {"azimuth": 10}), ("check_model", {})]
        bad = [("capture_viewport", {}), ("capture_viewport", {"view": "back"}), ("render_image", {"azimuth": "10"}),
               ("render_image", {"azimuth": True}), ("check_model", {"x": 1}), ("check_model", None),
               ("export_package", {"file_name": "a", "previews": [1], "description": "d"})]
        for name, args in good:
            self.assertIsNone(agent.input_problem(schemas[name], args), args)
        for name, args in bad:
            self.assertIsNotNone(agent.input_problem(schemas[name], args), args)


if __name__ == "__main__":
    unittest.main()
