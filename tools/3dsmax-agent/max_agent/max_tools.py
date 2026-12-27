"""The agent's tools, implemented with pymxs. Must be called on 3ds Max's main thread."""
import base64
import json
import math
import os
import re
import tempfile

import pymxs

rt = pymxs.runtime
MAX_OBJECTS = 200
MAX_RESULT = 6000

# A guard against accidents (a lost scene, a touched file), not a security sandbox.
BLOCKED = re.compile(
    r"\b(resetMaxFile|loadMaxFile|mergeMaxFile|saveMaxFile|quitMax|deleteFile|renameFile|copyFile|createFile|"
    r"openFile|makeDir|removeDir|setFileAttribute|exportFile|importFile|DOSCommand|HiddenDOSCommand|ShellLaunch|"
    r"python|dotNet\w*|createOLEObject|registry|fileIn|execute|encryptScript|saveNodes|"
    r"max\s+(?:reset|file|quit|save|hold|fetch)\w*|messageBox|queryBox|yesNoCancelBox|createDialog)\b|\binclude\s*[@\"]",
    re.IGNORECASE)


def run(name, args):
    return {"run_maxscript": run_maxscript,
            "get_scene_info": get_scene_info,
            "capture_viewport": capture_viewport}[name](args)


def run_maxscript(args):
    code = args["code"]
    blocked = BLOCKED.search(code)
    if blocked:
        return "Blocked for safety: '%s' is not allowed. Nothing was run." % blocked.group(0), True
    before = len(rt.objects)
    error = None
    result = None
    rt.setQuietMode(True)  # a modal dialog would freeze the agent
    try:
        with pymxs.undo(True, "AI Agent"):
            # One block: a syntax error anywhere means nothing runs, and variables stay local.
            result = rt.execute("(\n" + code + "\n)")
    except Exception as e:
        error = str(e)
    finally:
        rt.setQuietMode(False)
        rt.redrawViews()
    counts = "Objects in scene: %d before, %d after." % (before, len(rt.objects))
    if error is not None:
        return "%s\n%s" % (error[:MAX_RESULT], counts), True
    return "Result: %s\n%s" % (str(result)[:MAX_RESULT], counts), False


def _point(p):
    return [round(float(v), 3) for v in (p.x, p.y, p.z)]


def _describe(node):
    info = {"name": str(node.name), "class": str(rt.classOf(node)),
            "min": _point(node.min), "max": _point(node.max)}
    if node.parent is not None:
        info["parent"] = str(node.parent.name)
    if node.material is not None:
        info["material"] = str(node.material.name)
    modifiers = [str(rt.classOf(m)) for m in node.modifiers]
    if modifiers:
        info["modifiers"] = modifiers
    return info


def get_scene_info(args):
    nodes = list(rt.objects)
    return json.dumps({
        "max_version": str(rt.maxVersion()[0]),
        "system_unit": "%s x %s" % (rt.units.SystemScale, rt.units.SystemType),
        "one_cm_in_system_units": rt.units.decodeValue("1cm"),
        "object_count": len(nodes),
        "objects": [_describe(n) for n in nodes[:MAX_OBJECTS]],
    }, ensure_ascii=False), False


def orbit_axes(azimuth, elevation):
    """Right, up and backward axes of a camera looking at the origin (Z up, front = -Y)."""
    a, e = math.radians(azimuth), math.radians(elevation)
    back = (math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e))
    right = (math.cos(a), math.sin(a), 0.0)
    up = (back[1] * right[2] - back[2] * right[1],
          back[2] * right[0] - back[0] * right[2],
          back[0] * right[1] - back[1] * right[0])
    return right, up, back


CAPTURE = """(
    local oldSelection = selection as array
    local focusNode = %(focus)s
    %(view)s
    if focusNode != undefined then (
        select focusNode
        max zoomext sel
    ) else max tool zoomextents
    clearSelection()
    completeRedraw()
    local shot = try (viewport.getViewportDib()) catch undefined
    if shot == undefined do shot = gw.getViewportDib()
    local ratio = amin 1.0 (1200.0 / (amax shot.width shot.height))
    local out = bitmap ((shot.width * ratio) as integer) ((shot.height * ratio) as integer) filename:%(path)s
    copy shot out
    save out
    close out
    close shot
    if oldSelection.count > 0 do select (for o in oldSelection where isValidNode o collect o)
    true
)"""


def _mxs_string(text):
    return '"%s"' % text.replace("\\", "\\\\").replace('"', '\\"')


def _number(value, default):
    return float(value) if isinstance(value, (int, float)) else default


def capture_viewport(args):
    if args["view"] == "perspective":
        elevation = max(-80.0, min(80.0, _number(args.get("elevation"), 25.0)))
        rows = ["[%.6f,%.6f,%.6f]" % axis for axis in orbit_axes(_number(args.get("azimuth"), 35.0), elevation)]
        # Start well back along the view direction; zoom extents then sets the distance.
        view = ("viewport.setType #view_persp_user\n"
                "    viewport.setTM (inverse (matrix3 %s (%s * 1000.0)))" % (" ".join(rows), rows[2]))
    elif args["view"] in ("front", "left", "top"):
        view = "viewport.setType #view_%s" % args["view"]
    else:
        return "Unknown view.", True
    focus = "undefined"
    if isinstance(args.get("focus"), str) and args["focus"]:
        if rt.getNodeByName(args["focus"]) is None:
            return "No object named %r." % args["focus"], True
        focus = "getNodeByName %s" % _mxs_string(args["focus"])

    handle, path = tempfile.mkstemp(suffix=".png", prefix="max_agent_")
    os.close(handle)
    try:
        with pymxs.undo(False):
            rt.execute(CAPTURE % {"view": view, "focus": focus, "path": _mxs_string(path)})
        with open(path, "rb") as f:
            data = f.read()
    finally:
        os.remove(path)
    if not data:
        return "3ds Max returned an empty picture.", True
    return [{"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                         "data": base64.b64encode(data).decode("ascii")}}], False
