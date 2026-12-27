"""The agent's tools, implemented with pymxs. Must be called on 3ds Max's main thread.

Objects whose name starts with "Studio_" (lights, backdrop, cameras) are the photo set, not the
model: they are left out of checks, framing and the exported package.
"""
import base64
import json
import math
import os
import re
import shutil
import tempfile
import zipfile

import pymxs

from . import quality

rt = pymxs.runtime
MAX_OBJECTS = 300
MAX_RESULT = 6000
STUDIO = "studio_"
PREVIEW_SIZE = 1500
ARCHIVE_LIMIT_MB = 200
# 3dsky rejects .max files saved for 3ds Max 2023 or later (an older page says 2022 or later).
NEWEST_ACCEPTED = 2021

HOME = os.path.join(os.path.expanduser("~"), "MaxAgent")
TEXTURES = os.path.join(HOME, "Textures")
RENDERS = os.path.join(HOME, "Renders")
EXPORTS = os.path.join(HOME, "Exports")

# A guard against accidents (a lost scene, a touched file, an endless render), not a security sandbox.
BLOCKED = re.compile(
    r"\b(resetMaxFile|loadMaxFile|mergeMaxFile|saveMaxFile|quitMax|deleteFile|renameFile|copyFile|createFile|"
    r"openFile|makeDir|removeDir|setFileAttribute|exportFile|importFile|DOSCommand|HiddenDOSCommand|ShellLaunch|"
    r"python|dotNet\w*|createOLEObject|registry|fileIn|execute|encryptScript|saveNodes|"
    r"max\s+(?:reset|file|quit|save|hold|fetch|undo|redo|quick)\w*|messageBox|queryBox|yesNoCancelBox|createDialog)\b"
    r"|\binclude\s*[@\"]|\brender\s*(?:\(|\w+\s*:)",
    re.IGNORECASE)


class ToolError(Exception):
    """A failure to report to the model as it is written."""


def run(name, args):
    tool = {"run_maxscript": run_maxscript, "get_scene_info": get_scene_info, "capture_viewport": capture_viewport,
            "check_model": check_model, "render_image": render_image, "export_package": export_package}[name]
    quiet = rt.getQuietMode()
    rt.setQuietMode(True)  # a modal dialog would freeze the agent
    try:
        return tool(args), False
    except ToolError as e:
        return str(e), True
    finally:
        rt.setQuietMode(quiet)


def _execute(code, label=None):
    """Run MAXScript; with a label it is one undo step that is rolled back if it fails.

    pymxs.undo rolls back when an exception leaves the block but also swallows it, so the error has
    to be recorded inside: otherwise a broken script would look like a success.
    """
    outcome = {}
    try:
        with (pymxs.undo(True, label) if label else pymxs.undo(False)):
            try:
                outcome["value"] = rt.execute(code)
            except Exception as e:
                outcome["error"] = str(e) or type(e).__name__
                raise
    except Exception as e:
        outcome.setdefault("error", str(e) or type(e).__name__)
    if "error" in outcome:
        raise ToolError(outcome["error"][:MAX_RESULT])
    return outcome.get("value")


def _mxs_string(text):
    return '"%s"' % text.replace("\\", "\\\\").replace('"', '\\"')


def _mxs_nodes(nodes):
    return "(for h in #(%s) collect (maxOps.getNodeByHandle h))" % ",".join(
        str(int(n.inode.handle)) for n in nodes)


def _is_studio(node):
    return str(node.name).lower().startswith(STUDIO)


def _kind(node):
    """geometry, shape, light, camera, helper or other."""
    if str(rt.classOf(node)).lower() == "targetobject":
        return "helper"
    return {"geometryclass": "geometry"}.get(str(rt.superClassOf(node)).lower(), str(rt.superClassOf(node)).lower())


def _model_nodes():
    return [n for n in rt.objects if not _is_studio(n) and _kind(n) in ("geometry", "shape")]


# --- scripts and scene


def run_maxscript(args):
    code = args["code"]
    blocked = BLOCKED.search(code)
    if blocked:
        raise ToolError("Blocked: '%s' is not allowed. Nothing was run." % blocked.group(0).strip())
    before = len(rt.objects)
    try:
        # One block: a syntax error anywhere means nothing runs, and variables stay local.
        value = _execute("(\n" + code + "\n)", "AI Agent")
    except ToolError as e:
        raise ToolError("%s\nThe script was rolled back. Objects in scene: %d before, %d now."
                        % (e, before, len(rt.objects)))
    finally:
        rt.redrawViews()
    return "Result: %s\nObjects in scene: %d before, %d now." % (str(value)[:MAX_RESULT], before, len(rt.objects))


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


def _texture_files():
    os.makedirs(TEXTURES, exist_ok=True)
    found = []
    for folder, _, files in os.walk(TEXTURES):
        found += [os.path.join(folder, f) for f in files
                  if f.lower().endswith((".jpg", ".jpeg", ".png", ".tif", ".tiff", ".exr", ".tga", ".hdr"))]
    return sorted(found)[:200]


def get_scene_info(args):
    nodes = list(rt.objects)
    return json.dumps({
        "max_version": str(rt.maxVersion()[0]),
        "system_unit": "%s x %s" % (rt.units.SystemScale, rt.units.SystemType),
        "one_cm_in_system_units": rt.units.decodeValue("1cm"),
        "current_renderer": str(rt.classOf(rt.renderers.current)),
        "installed_renderers": [str(c) for c in rt.RendererClass.classes],
        "texture_folder": TEXTURES,
        "texture_files": _texture_files(),
        "object_count": len(nodes),
        "objects": [_describe(n) for n in nodes[:MAX_OBJECTS]],
    }, ensure_ascii=False)


# --- pictures


def orbit_axes(azimuth, elevation):
    """Right, up and backward axes of a camera looking at the origin (Z up, front = -Y)."""
    a, e = math.radians(azimuth), math.radians(elevation)
    back = (math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e))
    right = (math.cos(a), math.sin(a), 0.0)
    up = (back[1] * right[2] - back[2] * right[1],
          back[2] * right[0] - back[0] * right[2],
          back[0] * right[1] - back[1] * right[0])
    return right, up, back


def camera_position(low, high, axes, fov):
    """Where a square-image camera must stand for the box low..high to fill about 90% of the frame."""
    centre = [(a + b) / 2.0 for a, b in zip(low, high)]
    corners = [(x, y, z) for x in (low[0], high[0]) for y in (low[1], high[1]) for z in (low[2], high[2])]
    slope = math.tan(math.radians(fov) / 2) * 0.9
    distance = 0.0
    for corner in corners:
        offset = [c - m for c, m in zip(corner, centre)]
        right, up, back = [sum(o * a for o, a in zip(offset, axis)) for axis in axes]
        distance = max(distance, back + max(abs(right), abs(up)) / slope)
    return [m + axis * distance for m, axis in zip(centre, axes[2])]


def _angles(args):
    return args.get("azimuth", 35.0), max(-80.0, min(80.0, args.get("elevation", 15.0)))


def _vector(v):
    return "[%.6f,%.6f,%.6f]" % tuple(v)


def _focus_nodes(args):
    if not args.get("focus"):
        return _model_nodes()
    node = rt.getNodeByName(args["focus"])
    if node is None:
        raise ToolError("No object named '%s'." % args["focus"])
    return [node]


def _picture(make):
    """Call make(path) to write a JPEG, and return it as an image block."""
    handle, path = tempfile.mkstemp(suffix=".jpg", prefix="max_agent_")
    os.close(handle)
    try:
        make(path)
        with open(path, "rb") as f:
            data = f.read()
    finally:
        try:
            os.remove(path)
        except OSError:
            pass  # 3ds Max can still hold the file; it is only a temp file
    if not data:
        raise ToolError("3ds Max returned an empty picture.")
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                        "data": base64.b64encode(data).decode("ascii")}}


SAVE_SMALL = """
    fn saveSmall source path limit = (
        local ratio = amin 1.0 ((limit as float) / (amax source.width source.height))
        local small = bitmap (((source.width * ratio) as integer)) (((source.height * ratio) as integer)) filename:path
        copy source small
        save small
        close small
    )"""

CAPTURE = """(
%(helpers)s
    local oldSelection = selection as array
    local oldEdges = viewport.GetShowEdgeFaces()
    local hiddenSet = for o in objects where (matchPattern o.name pattern:"Studio_*") and not o.isHidden collect o
    local failure = undefined
    try (
        if hiddenSet.count > 0 do hide hiddenSet
        %(view)s
        viewport.SetRenderLevel #smoothhighlights
        viewport.SetShowEdgeFaces %(edges)s
        local target = %(nodes)s
        if target.count > 0 then (
            select target
            max zoomext sel
        ) else max tool zoomextents
        clearSelection()
        completeRedraw()
        local shot = gw.getViewportDib()
        saveSmall shot %(path)s 1200
        close shot
    ) catch (failure = getCurrentException())
    if hiddenSet.count > 0 do unhide hiddenSet
    viewport.SetShowEdgeFaces oldEdges
    if oldSelection.count > 0 do select oldSelection
    if failure != undefined do throw failure
    true
)"""


def capture_viewport(args):
    if args["view"] == "perspective":
        axes = orbit_axes(*_angles(args))
        # Start well back along the view direction; zoom extents then sets the distance.
        view = ("viewport.setType #view_persp_user\n        viewport.setTM (inverse (matrix3 %s (%s * 1000.0)))"
                % (" ".join(_vector(a) for a in axes), _vector(axes[2])))
    else:
        view = "viewport.setType #view_%s" % args["view"]
    nodes = _mxs_nodes(_focus_nodes(args))
    return [_picture(lambda path: _execute(CAPTURE % {
        "helpers": SAVE_SMALL, "view": view, "nodes": nodes, "path": _mxs_string(path),
        "edges": "true" if args.get("wireframe") else "false"}))]


RENDER = """(
%(helpers)s
    local cam = Freecamera name:"Studio_TempCamera"
    cam.fov = %(fov)s
    cam.transform = matrix3 %(axes)s %(position)s
    local failure = undefined
    try (
        local shot = render camera:cam outputwidth:%(size)d outputheight:%(size)d %(output)s vfb:off quiet:true
        if classOf shot != Bitmap do throw "The renderer returned no picture."
        saveSmall shot %(path)s 1200
        close shot
    ) catch (failure = getCurrentException())
    delete cam
    if failure != undefined do throw failure
    true
)"""


def _render_limits(final):
    """Settings that stop a render in time. Corona and V-Ray progressive can otherwise run forever."""
    seconds = 150 if final else 45
    name = str(rt.classOf(rt.renderers.current)).lower()
    if "corona" in name:
        return {"progressive_timeLimit": int(seconds * 1000), "progressive_passLimit": 60 if final else 15}, True
    if "v_ray" in name or "vray" in name:
        # With V-Ray's own frame buffer on, render() returns a black bitmap.
        return {"progressive_max_render_time": seconds / 60.0, "output_on": False}, False
    return {}, False


def _with_settings(settings, required, action):
    renderer = rt.renderers.current
    old = {}
    try:
        for key, value in settings.items():
            try:
                previous = getattr(renderer, key)
                setattr(renderer, key, value)
                old[key] = previous
            except Exception as e:
                if required:
                    raise ToolError("Not rendered: could not limit the render time (%s: %s)." % (key, e))
        return action()
    finally:
        for key, value in old.items():
            setattr(renderer, key, value)


def _file_name(text):
    name = re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_")
    if not name:
        raise ToolError("Use a name with English letters or digits.")
    return name[:60]


def render_image(args):
    nodes = _focus_nodes(args)
    if not nodes:
        raise ToolError("There is no model to render.")
    axes = orbit_axes(*_angles(args))
    fov = 25.0
    low = [min(_point(n.min)[i] for n in nodes) for i in range(3)]
    high = [max(_point(n.max)[i] for n in nodes) for i in range(3)]
    final = bool(args.get("save_as"))
    output, saved = "", None
    if final:
        os.makedirs(RENDERS, exist_ok=True)
        saved = os.path.join(RENDERS, _file_name(args["save_as"]) + ".jpg")
        output = "outputfile:" + _mxs_string(saved)
        if os.path.exists(saved):
            os.remove(saved)
    settings, required = _render_limits(final)
    image = _picture(lambda path: _with_settings(settings, required, lambda: _execute(RENDER % {
        "helpers": SAVE_SMALL, "fov": fov, "axes": " ".join(_vector(a) for a in axes),
        "position": _vector(camera_position(low, high, axes, fov)), "size": PREVIEW_SIZE if final else 800,
        "output": output, "path": _mxs_string(path)})))
    content = [image]
    if final:
        if not os.path.exists(saved):
            raise ToolError("The render finished but no file was written.")
        content.append({"type": "text", "text": "Saved preview: " + os.path.basename(saved)})
    return content


# --- checks and delivery

# One tab-separated line per object; -1 means "could not be measured".
MEASURE = """(
    fn measure n = (
        local m = undefined
        local faces = -1, open = -1, iso = -1, tiny = -1, polys = -1, ngons = -1, uv = -1
        try (m = snapshotAsMesh n) catch ()
        if m != undefined do (
            faces = m.numfaces
            try (open = (meshop.getOpenEdges m).numberSet) catch ()
            try (iso = (meshop.getIsoVerts m).numberSet) catch ()
            try (uv = if (meshop.getMapSupport m 1) and (meshop.getNumMapVerts m 1) > 0 then 1 else 0) catch ()
            if faces <= 150000 do try (
                tiny = 0
                for f = 1 to faces do (
                    local v = getFace m f
                    local a = getVert m v.x
                    if (length (cross ((getVert m v.y) - a) ((getVert m v.z) - a))) < 1e-7 do tiny += 1
                )
            ) catch (tiny = -1)
            delete m
        )
        if (classOf n) == Editable_Poly and n.modifiers.count == 0 do try (
            polys = polyop.getNumFaces n
            ngons = 0
            for f = 1 to polys where (polyop.getFaceDeg n f) > 4 do ngons += 1
        ) catch ()
        #(faces, open, iso, tiny, polys, ngons, uv)
    )
    local out = stringstream ""
    for n in %(nodes)s do (
        for value in (measure n) do format "%%\\t" value to:out
        format "\\n" to:out
    )
    out as string
)"""
MEASURES = ("faces", "open_edges", "isolated_vertices", "zero_area_faces", "polygons", "ngons", "uv")


def _materials(material):
    """The material and everything under it, for Multi/Sub-Object."""
    if material is None:
        return []
    if "multi" in str(rt.classOf(material)).lower():
        return [m for sub in material.materialList for m in _materials(sub)]
    return [material]


def _textures_of(node):
    if node.material is None:
        return []
    return [str(f) for f in (rt.usedMaps(node.material) or [])]


def _resolve(path):
    """Full path of a texture, looking in the agent's folder too, or None if it is missing."""
    for candidate in (path, os.path.join(TEXTURES, os.path.basename(path))):
        if os.path.isfile(candidate):
            return candidate
    return None


def _collect():
    nodes = _model_nodes()
    lines = str(_execute(MEASURE % {"nodes": _mxs_nodes(nodes)})).strip().splitlines() if nodes else []
    if len(lines) != len(nodes):
        raise ToolError("The geometry could not be measured.")
    parts = []
    for node, line in zip(nodes, lines):
        part = dict(zip(MEASURES, (int(v) for v in line.split("\t") if v.strip())))
        t = node.transform
        rows = [_point(r) for r in (t.row1, t.row2, t.row3)]
        materials = _materials(node.material)
        part.update({
            "name": str(node.name), "kind": _kind(node), "class": str(rt.classOf(node)),
            "min": _point(node.min), "max": _point(node.max),
            "scale": [math.sqrt(sum(v * v for v in r)) for r in rows],
            "aligned": all(abs(rows[i][i] - 1) < 0.002 for i in range(3)),
            "modifiers": len(node.modifiers), "grouped": bool(rt.isGroupMember(node)),
            "hidden": bool(node.isHidden),
            "materials": [(str(m.name), str(rt.classOf(m))) for m in materials],
            "missing_textures": [f for f in _textures_of(node) if _resolve(f) is None],
        })
        parts.append(part)
    extras = [str(n.name) for n in rt.objects if not _is_studio(n) and _kind(n) not in ("geometry", "shape")
              and not rt.isGroupHead(n)]
    return {"parts": parts, "extras": extras, "cm": float(rt.units.decodeValue("1cm")),
            "millimetres": str(rt.units.SystemType).lower() == "millimeters" and float(rt.units.SystemScale) == 1.0}


def check_model(args):
    return json.dumps(quality.review(_collect()), ensure_ascii=False)


# Only saveMaxFile can write an older format, and it writes the whole scene. So the scene is put on
# hold, stripped to the model, saved, and fetched back, whatever happens in between.
SAVE_MAX = """(
    if (holdMaxFile()) == false do throw "Could not hold the scene."
    local failure = undefined
    try (
        local keep = %(nodes)s
        delete (for o in objects where (findItem keep o) == 0 collect o)
        if (saveMaxFile %(max)s saveAsVersion:%(year)d useNewFile:false clearNeedSaveFlag:false quiet:true) == false do
            throw "3ds Max could not save the file."
    ) catch (failure = getCurrentException())
    fetchMaxFile quiet:true
    if failure != undefined do throw failure
    true
)"""

# FBX 2014, quads kept: 3dsky checks the FBX in 3ds Max 2014.
SAVE_FBX = """(
    local nodes = %(nodes)s
    local oldSelection = selection as array
    local fbx = "ok"
    try (
        pluginManager.loadClass FbxExporter
        FBXExporterSetParam "FileVersion" "FBX201400"
        FBXExporterSetParam "Triangulate" false
        FBXExporterSetParam "SmoothingGroups" true
        FBXExporterSetParam "Animation" false
        FBXExporterSetParam "Cameras" false
        FBXExporterSetParam "Lights" false
        select nodes
        exportFile %(fbx)s #noPrompt selectedOnly:true using:FBXEXP
    ) catch (fbx = getCurrentException())
    clearSelection()
    if oldSelection.count > 0 do select oldSelection
    fbx
)"""


def max_year():
    return int(rt.maxVersion()[0]) // 1000 + 1998


def _save_model(nodes, max_file, fbx_file):
    """Write both files; returns "ok" or why the FBX failed. Node references are stale afterwards."""
    fbx = str(_execute(SAVE_FBX % {"nodes": _mxs_nodes(nodes), "fbx": _mxs_string(fbx_file)}))
    _execute(SAVE_MAX % {"nodes": _mxs_nodes(nodes), "max": _mxs_string(max_file), "year": max_year() - 3})
    if not os.path.isfile(max_file):
        raise ToolError("3ds Max did not write the .max file.")
    return "ok" if fbx == "ok" and os.path.isfile(fbx_file) else fbx


def _zip(content, archive):
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(os.listdir(content)):
            z.write(os.path.join(content, f), f)


def lower_version(folder):
    """Re-save an exported package for the oldest 3ds Max this one can write. Replaces the open scene."""
    name = os.path.basename(os.path.normpath(folder))
    packages = [d for d in (name, re.sub(r"_v\d+$", "", name)) if os.path.isfile(os.path.join(folder, d, d + ".max"))]
    if not packages:
        raise ToolError("not a package: " + folder)
    content = os.path.join(folder, packages[0])
    max_file = os.path.join(content, packages[0] + ".max")
    lowered = os.path.join(folder, packages[0] + "_lower.max")
    year = max_year() - 3
    _execute("""(
        if (loadMaxFile %s useFileUnits:true quiet:true) == false do throw "The file could not be opened."
        if objects.count == 0 do throw "The file is empty."
        for o in objects where o.material == undefined or (matchPattern ((classOf o.material) as string) pattern:"*missing*") do
            throw ("Material lost on " + o.name + ". Is the same renderer installed in this 3ds Max?")
        if (saveMaxFile %s saveAsVersion:%d useNewFile:false quiet:true) == false do throw "The file could not be saved."
        true
    )""" % (_mxs_string(max_file), _mxs_string(lowered), year))
    if not os.path.isfile(lowered):
        raise ToolError("3ds Max did not write the file.")
    os.replace(lowered, max_file)
    _zip(content, os.path.join(folder, packages[0] + ".zip"))
    return year


def export_package(args):
    report = quality.review(_collect())
    if report["errors"]:
        raise ToolError("Not exported. Fix these first:\n- " + "\n- ".join(report["errors"]))
    previews = [os.path.join(RENDERS, _file_name(os.path.splitext(p)[0]) + ".jpg") for p in args["previews"]]
    absent = [os.path.basename(p) for p in previews if not os.path.isfile(p)]
    if absent or len(set(previews)) < 3:
        raise ToolError("Not exported. Three different previews saved with render_image are needed. Missing: %s"
                        % (", ".join(absent) or "more previews"))
    nodes = _model_nodes()
    textures = {}
    for node in nodes:
        for used in _textures_of(node):
            source = _resolve(used)
            other = textures.setdefault(os.path.basename(source).lower(), source)
            if os.path.normcase(os.path.abspath(other)) != os.path.normcase(os.path.abspath(source)):
                raise ToolError("Two different textures share the name %s. Rename one." % os.path.basename(source))

    name = _file_name(args["file_name"])
    folder, n = os.path.join(EXPORTS, name), 2
    while os.path.exists(folder):
        folder, n = os.path.join(EXPORTS, "%s_v%d" % (name, n)), n + 1
    content = os.path.join(folder, name)
    os.makedirs(content)
    max_file = os.path.join(content, name + ".max")
    fbx = _save_model(nodes, max_file, os.path.join(content, name + ".fbx"))
    # Beside the .max file, because that is where 3ds Max looks when a stored texture path is gone.
    for source in textures.values():
        shutil.copy2(source, content)
    archive = os.path.join(folder, name + ".zip")
    _zip(content, archive)
    for i, preview in enumerate(previews, 1):
        shutil.copy2(preview, os.path.join(folder, "preview_%d.jpg" % i))
    with open(os.path.join(folder, "description.txt"), "w", encoding="utf-8-sig") as f:
        f.write(args["description"])
    size = os.path.getsize(archive) / 1048576.0
    notes = list(report["warnings"])
    year = max_year() - 3
    if year > NEWEST_ACCEPTED:
        notes.append("The .max file is saved for 3ds Max %d, the oldest this version can write, but 3dsky rejects files "
                     "saved for 2023 or later. Tell the user the last step: open 3ds Max 2024, start the agent there, "
                     "press the version button and pick this folder; it is then re-saved for 2021." % year)
    if fbx != "ok":
        notes.append("The FBX copy was not written: %s" % fbx)
    if size > ARCHIVE_LIMIT_MB:
        notes.append("The archive is over 3dsky's %d MB limit." % ARCHIVE_LIMIT_MB)
    return json.dumps({"folder": folder, "archive_mb": round(size, 1), "textures": len(textures),
                       "max_file_version": year, "remaining_warnings": notes}, ensure_ascii=False)


# --- self-test


def self_test():
    """Try every tool on a small object in an empty scene; returns [(step, passed, detail)]."""
    if len(rt.objects):
        raise ToolError("The scene is not empty.")
    results = []

    def step(label, action):
        try:
            detail = action()
            results.append((label, True, str(detail or "")))
        except Exception as e:
            results.append((label, False, "%s: %s" % (type(e).__name__, e)))

    def call(name, args, expect_error=False):
        content, is_error = run(name, args)
        if is_error != expect_error:
            raise ToolError(str(content)[:1500])
        return content

    def build():
        call("run_maxscript", {"code": 'local b = Box name:"Test_Block" length:100 width:100 height:100 mapcoords:true\n'
                               'b.material = PhysicalMaterial name:"Test_Grey"\nconvertToPoly b\nb.name'})
        if len(rt.objects) != 1:
            raise ToolError("%d objects instead of 1" % len(rt.objects))

    def rollback():
        call("run_maxscript", {"code": 'Box name:"Test_Failed"\nthrow "deliberate"'}, expect_error=True)
        if len(rt.objects) != 1:
            raise ToolError("a failed script left objects behind")

    def picture(name, args):
        return "%d KB" % (len(call(name, args)[0]["source"]["data"]) * 3 // 4096)

    def measure():
        part = _collect()["parts"][0]
        wanted = {"faces": 12, "open_edges": 0, "isolated_vertices": 0, "zero_area_faces": 0, "polygons": 6, "ngons": 0, "uv": 1}
        wrong = {k: part[k] for k in wanted if part[k] != wanted[k]}
        if wrong:
            raise ToolError("unexpected measurements %s" % wrong)

    def save():
        folder = tempfile.mkdtemp(prefix="max_agent_")
        try:
            files = [os.path.join(folder, "test" + ext) for ext in (".max", ".fbx")]
            fbx = _save_model(_model_nodes(), files[0], files[1])
            if len(rt.objects) != 1:
                raise ToolError("the scene did not come back after saving")
            if fbx != "ok":
                raise ToolError("FBX: " + fbx)
            return "saved for 3ds Max %d" % (max_year() - 3)
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    step("scene info", lambda: "3ds Max %d, %s" % (max_year(), json.loads(call("get_scene_info", {}))["current_renderer"]))
    step("build", build)
    step("rollback", rollback)
    step("viewport", lambda: picture("capture_viewport", {"view": "perspective"}))
    step("wireframe", lambda: picture("capture_viewport", {"view": "front", "wireframe": True}))
    step("measure", measure)
    step("render", lambda: picture("render_image", {}))
    step("save", save)
    for node in [n for n in rt.objects if str(n.name).startswith("Test_")]:
        rt.delete(node)
    return results
