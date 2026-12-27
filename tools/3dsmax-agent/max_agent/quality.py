"""Decides whether a measured model is fit to sell. Plain data in, plain data out.

Errors block the export; warnings need a look but can be deliberate.
"""
import re

DEFAULT_NAME = re.compile(
    r"^(Box|ChamferBox|Cylinder|ChamferCyl|Sphere|GeoSphere|Plane|Cone|Tube|Torus|Pyramid|Teapot|Capsule|Spindle|"
    r"OilTank|Hedra|Prism|Gengon|Loft|Line|Rectangle|Circle|Ellipse|Arc|NGon|Star|Text|Helix|Object|Mesh)\d*$", re.I)
DEFAULT_MATERIAL = re.compile(r"^(\d+ - Default|(Material|Mtl|PhysicalMaterial|VRayMtl|CoronaPhysicalMtl)[ #_]*\d*)$", re.I)


def _names(parts, limit=8):
    names = [p["name"] for p in parts]
    return ", ".join(names[:limit]) + (" and %d more" % (len(names) - limit) if len(names) > limit else "")


def review(scene):
    parts = scene["parts"]
    if not parts:
        return {"ready": False, "errors": ["The scene has no model."], "warnings": [], "summary": {}}
    errors, warnings = [], []

    def check(where, message, test):
        bad = [p for p in parts if test(p)]
        if bad:
            where.append("%s: %s" % (message, _names(bad)))

    check(errors, "Splines left in the model (convert to Editable Poly or delete)", lambda p: p["kind"] == "shape")
    check(errors, "Default object names", lambda p: DEFAULT_NAME.match(p["name"]))
    check(errors, "Names must use English letters, digits and _", lambda p: not re.match(r"^[A-Za-z0-9_.\- ]+$", p["name"]))
    check(errors, "No material", lambda p: not p["materials"])
    check(errors, "Default material names", lambda p: any(DEFAULT_MATERIAL.match(m[0]) for m in p["materials"]))
    check(errors, "Texture files missing on disk", lambda p: p["missing_textures"])
    check(errors, "No UV coordinates on map channel 1", lambda p: p["uv"] == 0)
    check(errors, "Isolated vertices", lambda p: p["isolated_vertices"] > 0)
    check(errors, "Zero-area faces", lambda p: p["zero_area_faces"] > 0)
    check(errors, "Empty or unreadable mesh", lambda p: p["faces"] <= 0)
    check(errors, "Scale is not 100% (ResetXForm, then collapse)", lambda p: any(abs(s - 1) > 0.002 for s in p["scale"]))
    check(errors, "Still grouped (3dsky wants models ungrouped)", lambda p: p["grouped"])
    check(errors, "Hidden parts", lambda p: p["hidden"])

    seen, names = {}, {}
    for p in parts:
        seen.setdefault((tuple(p["min"]), tuple(p["max"]), p["faces"]), []).append(p)
        names.setdefault(p["name"].lower(), []).append(p)
    for group in seen.values():
        if len(group) > 1:
            errors.append("Identical objects in the same place (delete the copies): " + _names(group))
    for group in names.values():
        if len(group) > 1:
            errors.append("Duplicate object name: " + group[0]["name"])

    check(warnings, "Open edges (fine only where nobody can see them)", lambda p: p["open_edges"] > 0)
    check(warnings, "Many polygons with more than 4 sides", lambda p: p["polygons"] > 0 and p["ngons"] > 0.05 * p["polygons"])
    check(warnings, "Not a collapsed Editable Poly, so topology was not fully checked", lambda p: p["polygons"] < 0)
    check(warnings, "Rotation not reset (ResetXForm)", lambda p: not p["aligned"])
    unmeasured = [p for p in parts if min(p["open_edges"], p["isolated_vertices"], p["zero_area_faces"], p["uv"]) < 0]
    if unmeasured:
        warnings.append("Some checks could not run (too dense or unsupported): " + _names(unmeasured))

    classes = sorted({m[1] for p in parts for m in p["materials"]})
    if classes and not any("corona" in c.lower() or "vray" in c.lower() for c in classes):
        warnings.append("Materials are %s. 3dsky buyers mostly work in Corona or V-Ray." % ", ".join(classes))
    if len(classes) > 1:
        warnings.append("Mixed material types: " + ", ".join(classes))
    if not scene["millimetres"]:
        warnings.append("System unit is not millimetres. State the unit in the description.")
    if scene["extras"]:
        warnings.append("Objects that will not be exported: " + ", ".join(scene["extras"][:8]))

    low = [min(p["min"][i] for p in parts) for i in range(3)]
    high = [max(p["max"][i] for p in parts) for i in range(3)]
    size = [(b - a) / scene["cm"] for a, b in zip(low, high)]
    if abs(low[2]) / scene["cm"] > 0.2:
        warnings.append("The lowest point is %.1f cm from the ground." % (low[2] / scene["cm"]))
    if any(abs(low[i] + high[i]) / 2 > 0.1 * max(high[i] - low[i], scene["cm"]) for i in (0, 1)):
        warnings.append("The model is not centred on the origin.")
    if max(size) > 1500 or max(size) < 2:
        warnings.append("Suspicious real-world size.")
    faces = sum(max(p["faces"], 0) for p in parts)
    if faces < 5000:
        warnings.append("Only %d triangles: probably too simple to sell." % faces)
    if faces > 3000000:
        warnings.append("%d triangles is heavy for buyers." % faces)
    return {"ready": not errors, "errors": errors, "warnings": warnings, "summary": {
        "objects": len(parts), "triangles": faces, "polygons": sum(max(p["polygons"], 0) for p in parts),
        "size_cm": [round(s, 1) for s in size], "materials": sorted({m[0] for p in parts for m in p["materials"]})}}
