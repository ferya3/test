#!/usr/bin/env python3
"""
Parametric laser-cut enclosure for a stereo Bluetooth speaker
with two rectangular drivers (96 x 30 x 22 mm body, 112 mm over the ears)
mounted back to back: one on the front panel, one on the back panel.

Outputs (in ./out):
  speaker_box.svg   cut file (red hairline = cut), units: mm
  speaker_box.dxf   same geometry for LaserWorks / RDWorks / LightBurn
  sheet.png         preview of the cut sheet
  assembled.png     3D preview of the assembled box

Needs:  pip install shapely ezdxf matplotlib cairosvg
"""
import itertools
import math
import pathlib

import ezdxf
import numpy as np
from shapely import constrained_delaunay_triangles
from shapely.geometry import Point, Polygon, box as rect
from shapely.ops import unary_union

# ----------------------------------------------------------------- parameters
T = 3.0             # sheet thickness (MDF / plywood). Measure yours!
KERF = 0.15         # laser kerf (mm). Bigger -> tighter joints
FINGER = 12.0       # target finger width

SPK_L, SPK_H, SPK_D = 96.0, 30.0, 22.0   # driver body
SPK_EAR_L = 112.0                        # length over the mounting ears
EAR_HOLE_PITCH = 104.0  # centre-to-centre of the two ear holes  >>> MEASURE <<<
EAR_HOLE_D = 3.2        # M3 (use 2.7 for M2.5)
GRILLE = "holes"        # "holes" = honeycomb grille, "open" = one window (use fabric)
GRILLE_W, GRILLE_H = 86.0, 22.0          # grille area per driver (inside the frame)
GRILLE_HOLE_D, GRILLE_PITCH = 3.0, 4.4

SIDE_CLEAR = 3.0    # clearance ear <-> side wall
IN_H = 50.0         # internal height
MAGNET_GAP = 30.0   # free space between the two magnets (battery + board)
IN_D = 2 * SPK_D + MAGNET_GAP   # internal depth (front panel -> back panel)

# controls on the side panels, in the free space between the magnets
# (y measured from the panel centre)
SWITCH = dict(y=10.0, w=13.0, h=19.0)    # right side: KCD1 mini rocker (13 x 19)
VOLUME = dict(y=-13.0, d=7.2)            # right side: volume pot bushing (M7)
USB_C = dict(y=6.0, w=4.5, h=10.0)       # left side: Type-C charge port (upright)
LED = dict(y=-10.0, d=3.2)               # left side: 3 mm charge/status LED

CORNER_LEG = 16.0   # triangular corner blocks for the back-panel screws
CORNER_LAYERS = 3   # stacked layers per block (3 x 3 mm = 9 mm)
CORNER_HOLE = 4.5   # screw position from the inner corner
PILOT_D = 2.2       # pilot hole in the blocks (M3 self-tapping)
BACK_SCREW_D = 3.4

# ---------------------------------------------------------------- derived size
IN_W = SPK_EAR_L + 2 * SIDE_CLEAR
W = IN_W + 2 * T          # outer width
H = IN_H + 2 * T          # outer height
D = T + IN_D              # depth of the finger-jointed shell (back panel adds T)

OUT = pathlib.Path(__file__).with_name("out")

# --------------------------------------------------------- finger-joint solver
# 3D frame: x = width, y = height (up), z = depth (0 = front face).
PANELS = {
    "front":  dict(slab=[(0, W), (0, H), (0, T)],     axes=(0, 1)),
    "top":    dict(slab=[(0, W), (H - T, H), (0, D)], axes=(0, 2)),
    "bottom": dict(slab=[(0, W), (0, T), (0, D)],     axes=(0, 2)),
    "left":   dict(slab=[(0, T), (0, H), (0, D)],     axes=(2, 1)),
    "right":  dict(slab=[(W - T, W), (0, H), (0, D)], axes=(2, 1)),
}
# which panel gets the first (and last) finger of a joint
FIRST = {"front": 0, "top": 1, "bottom": 1, "left": 2, "right": 2}


def inter(a, b):
    return [(max(a[i][0], b[i][0]), min(a[i][1], b[i][1])) for i in range(3)]


def nonempty(bx):
    return all(hi - lo > 1e-9 for lo, hi in bx)


def subtract_intervals(lo, hi, cuts):
    out = [(lo, hi)]
    for c0, c1 in cuts:
        nxt = []
        for a, b in out:
            if c1 <= a or c0 >= b:
                nxt.append((a, b))
                continue
            if c0 > a:
                nxt.append((a, c0))
            if c1 < b:
                nxt.append((c1, b))
        out = nxt
    return [iv for iv in out if iv[1] - iv[0] > 1e-9]


def joint_pieces():
    """Split every shared volume between panels into owned pieces."""
    pieces = []
    names = list(PANELS)
    for a, b in itertools.combinations(names, 2):
        I = inter(PANELS[a]["slab"], PANELS[b]["slab"])
        if not nonempty(I):
            continue
        ax = max(range(3), key=lambda i: I[i][1] - I[i][0])
        thirds = [c for c in names if c not in (a, b)
                  and nonempty(inter(I, PANELS[c]["slab"]))]
        cuts = [PANELS[c]["slab"][ax] for c in thirds]
        first, second = sorted((a, b), key=lambda p: FIRST[p])
        for lo, hi in subtract_intervals(*I[ax], cuts):
            n = max(3, int(round((hi - lo) / FINGER)))
            n += (n % 2 == 0)
            step = (hi - lo) / n
            for i in range(n):
                bx = list(I)
                bx[ax] = (lo + i * step, lo + (i + 1) * step)
                pieces.append((bx, first if i % 2 == 0 else second))
    for tri in itertools.combinations(names, 3):
        I = inter(inter(PANELS[tri[0]]["slab"], PANELS[tri[1]]["slab"]),
                  PANELS[tri[2]]["slab"])
        if nonempty(I):
            pieces.append((I, min(tri, key=lambda p: FIRST[p])))
    return pieces


def panel_outline(name, pieces):
    p = PANELS[name]
    a0, a1 = p["axes"]
    s = p["slab"]
    shape = rect(s[a0][0], s[a1][0], s[a0][1], s[a1][1])
    cut = [rect(bx[a0][0], bx[a1][0], bx[a0][1], bx[a1][1])
           for bx, owner in pieces
           if owner != name and nonempty(inter(bx, s))]
    return shape.difference(unary_union(cut)) if cut else shape


def check_shell(outlines):
    """Every point of the shell must belong to exactly one panel."""
    bad = 0
    for x in np.arange(0.1317, W, 0.7071):
        for y in np.arange(0.1123, H, 0.5303):
            for z in np.arange(0.1731, D, 0.6127):
                pt = (x, y, z)
                inside_any = False
                owners = 0
                for n, p in PANELS.items():
                    s = p["slab"]
                    if all(s[i][0] <= pt[i] <= s[i][1] for i in range(3)):
                        inside_any = True
                        a0, a1 = p["axes"]
                        if outlines[n].contains(Point(pt[a0], pt[a1])):
                            owners += 1
                if inside_any and owners != 1:
                    bad += 1
    return bad


# ------------------------------------------------------------------- features
def rrect(cx, cy, w, h, r):
    r = min(r, w / 2 - 1e-3, h / 2 - 1e-3)
    return rect(cx - w / 2 + r, cy - h / 2 + r,
                cx + w / 2 - r, cy + h / 2 - r).buffer(r, quad_segs=16)


def speaker_features():
    """Grille + ear holes of one driver, centred on a W x H panel."""
    holes_poly, circles = [], []
    for cx, cy in [(W / 2, H / 2)]:
        area = rrect(cx, cy, GRILLE_W, GRILLE_H, GRILLE_H / 2)
        if GRILLE == "open":
            holes_poly.append(area)
        else:
            r = GRILLE_HOLE_D / 2
            dy = GRILLE_PITCH * math.sqrt(3) / 2
            inner = area.buffer(-r - 0.2)
            rows = int(GRILLE_H / dy) + 2
            cols = int(GRILLE_W / GRILLE_PITCH) + 2
            for j in range(-rows, rows + 1):
                for i in range(-cols, cols + 1):
                    px = cx + i * GRILLE_PITCH + (GRILLE_PITCH / 2 if j % 2 else 0)
                    py = cy + j * dy
                    if inner.contains(Point(px, py)):
                        circles.append((px, py, r))
        for sx in (-1, 1):
            circles.append((cx + sx * EAR_HOLE_PITCH / 2, cy, EAR_HOLE_D / 2))
    return holes_poly, circles


def back_panel():
    holes, circles = speaker_features()
    k = T + CORNER_HOLE
    for x in (k, W - k):
        for y in (k, H - k):
            circles.append((x, y, BACK_SCREW_D / 2))
    return rect(0, 0, W, H).difference(unary_union(holes)), circles


def side_controls(outline, which):
    """Side panels are drawn in (z, y); controls sit between the magnets."""
    zc, yc = T + SPK_D + MAGNET_GAP / 2, H / 2
    if which == "right":
        holes = [rect(zc - SWITCH["w"] / 2, yc + SWITCH["y"] - SWITCH["h"] / 2,
                      zc + SWITCH["w"] / 2, yc + SWITCH["y"] + SWITCH["h"] / 2)]
        circles = [(zc, yc + VOLUME["y"], VOLUME["d"] / 2)]
    else:
        holes = [rrect(zc, yc + USB_C["y"], USB_C["w"], USB_C["h"], 1.5)]
        circles = [(zc, yc + LED["y"], LED["d"] / 2)]
    return outline.difference(unary_union(holes)), circles


def corner_block():
    L = CORNER_LEG
    return Polygon([(0, 0), (L, 0), (0, L)]), [(CORNER_HOLE, CORNER_HOLE, PILOT_D / 2)]


# --------------------------------------------------------------------- output
def with_kerf(poly, circles):
    k = KERF / 2
    return (poly.buffer(k, join_style="mitre", mitre_limit=3),
            [(x, y, max(r - k, 0.2)) for x, y, r in circles])


def build_parts():
    pieces = joint_pieces()
    outlines = {n: panel_outline(n, pieces) for n in PANELS}
    bad = check_shell(outlines)
    if bad:
        raise SystemExit(f"finger joints overlap or leave gaps at {bad} points")
    fh, fc = speaker_features()
    parts = {
        "front": (outlines["front"].difference(unary_union(fh)) if fh else outlines["front"], fc),
        "back": back_panel(),
        "top": (outlines["top"], []),
        "bottom": (outlines["bottom"], []),
        "left": side_controls(outlines["left"], "left"),
        "right": side_controls(outlines["right"], "right"),
    }
    blk = corner_block()
    for i in range(4 * CORNER_LAYERS):
        parts[f"block{i + 1}"] = blk
    return parts, outlines


def layout(parts, gap=4.0, margin=5.0):
    """Place parts on a sheet; returns {name: (dx, dy)} and sheet size."""
    pos, y = {}, margin
    width = margin
    for row in (("front", "back"), ("top", "bottom")):
        x, row_h = margin, 0
        for n in row:
            b = parts[n][0].bounds
            pos[n] = (x - b[0], y - b[1])
            x += (b[2] - b[0]) + gap
            row_h = max(row_h, b[3] - b[1])
        width = max(width, x - gap + margin)
        y += row_h + gap
    x = margin
    row_h = 0
    for n in ("left", "right"):
        b = parts[n][0].bounds
        pos[n] = (x - b[0], y - b[1])
        x += (b[2] - b[0]) + gap
        row_h = max(row_h, b[3] - b[1])
    blocks = [n for n in parts if n.startswith("block")]
    cell = CORNER_LEG + 3
    per_col = max(1, int((row_h + 3) // cell))
    for i, n in enumerate(blocks):
        pos[n] = (x + (i // per_col) * cell, y + (i % per_col) * cell)
    sheet_w = max(width, x + math.ceil(len(blocks) / per_col) * cell + margin)
    sheet_h = y + row_h + margin
    return pos, sheet_w, sheet_h


def rings(poly):
    geoms = getattr(poly, "geoms", [poly])
    for g in geoms:
        yield list(g.exterior.coords)
        for it in g.interiors:
            yield list(it.coords)


def write_svg(parts, pos, sw, sh, path):
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{sw:.2f}mm" '
           f'height="{sh:.2f}mm" viewBox="0 0 {sw:.3f} {sh:.3f}">',
           '<g fill="none" stroke="#ff0000" stroke-width="0.1">']
    for n, (poly, circles) in parts.items():
        poly, circles = with_kerf(poly, circles)
        dx, dy = pos[n]
        out.append(f'<g id="{n}">')
        d = " ".join("M " + " L ".join(f"{x + dx:.3f},{sh - (y + dy):.3f}"
                                         for x, y in ring[:-1]) + " Z"
                     for ring in rings(poly))
        out.append(f'<path d="{d}"/>')
        for x, y, r in circles:
            out.append(f'<circle cx="{x + dx:.3f}" cy="{sh - (y + dy):.3f}" r="{r:.3f}"/>')
        out.append("</g>")
    out.append("</g></svg>")
    path.write_text("\n".join(out))


def write_dxf(parts, pos, path):
    doc = ezdxf.new("R2010", setup=True)
    doc.units = ezdxf.units.MM
    msp = doc.modelspace()
    for n, (poly, circles) in parts.items():
        poly, circles = with_kerf(poly, circles)
        dx, dy = pos[n]
        for ring in rings(poly):
            msp.add_lwpolyline([(x + dx, y + dy) for x, y in ring[:-1]],
                               close=True, dxfattribs={"color": 1})
        for x, y, r in circles:
            msp.add_circle((x + dx, y + dy), r, dxfattribs={"color": 1})
    doc.saveas(path)


def render_sheet(svg_path, png_path):
    import cairosvg
    svg = svg_path.read_text().replace('stroke-width="0.1"', 'stroke-width="0.35"')
    svg = svg.replace('fill="none"', 'fill="#e9d3b0"', 1)
    svg = svg.replace("<g fill=", '<rect width="100%" height="100%" fill="white"/><g fill-rule="evenodd" fill=', 1)
    cairosvg.svg2png(bytestring=svg.encode(), write_to=str(png_path), output_width=2000)


def render_3d(parts, outlines, png_path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection

    def solid(poly, circles, axes, third, rng):
        poly = poly.difference(unary_union([Point(x, y).buffer(r, quad_segs=3)
                                            for x, y, r in circles])) if circles else poly
        faces = []

        def to3(u, v, w):
            p = [0.0, 0.0, 0.0]
            p[axes[0]], p[axes[1]], p[third] = u, v, w
            return (p[0], p[2], p[1])          # matplotlib: z up
        for g in getattr(poly, "geoms", [poly]):
            for tri in constrained_delaunay_triangles(g).geoms:
                c = list(tri.exterior.coords)[:3]
                for w in rng:
                    faces.append([to3(u, v, w) for u, v in c])
        for ring in rings(poly):
            for (u0, v0), (u1, v1) in zip(ring[:-1], ring[1:]):
                faces.append([to3(u0, v0, rng[0]), to3(u1, v1, rng[0]),
                              to3(u1, v1, rng[1]), to3(u0, v0, rng[1])])
        return faces

    fig = plt.figure(figsize=(8, 6), dpi=200)
    ax = fig.add_subplot(projection="3d")
    third_of = {"front": 2, "top": 1, "bottom": 1, "left": 0, "right": 0}
    colours = {"front": "#c9a26b", "top": "#e0c08e", "bottom": "#e0c08e",
               "left": "#d8b27c", "right": "#d8b27c", "back": "#b8915c"}
    for n in ("back", "bottom", "left", "right", "top", "front"):
        poly, circles = parts[n]
        if n == "back":
            f = solid(poly, circles, (0, 1), 2, (D, D + T))
        else:
            rng = PANELS[n]["slab"][third_of[n]]
            f = solid(poly, circles, PANELS[n]["axes"], third_of[n], rng)
        ax.add_collection3d(Poly3DCollection(f, facecolor=colours[n],
                                             edgecolor="none", alpha=1.0))
    # dark driver faces behind the grille
    cx, cy = W / 2, H / 2
    for z in (T + 0.5, D - 0.5):
        ax.add_collection3d(Poly3DCollection(
            [[(cx - SPK_L / 2, z, cy - SPK_H / 2), (cx + SPK_L / 2, z, cy - SPK_H / 2),
              (cx + SPK_L / 2, z, cy + SPK_H / 2), (cx - SPK_L / 2, z, cy + SPK_H / 2)]],
            facecolor="#222222"))
    ax.set_xlim(0, W)
    ax.set_ylim(0, D + T)
    ax.set_zlim(0, H)
    ax.set_box_aspect((W, D + T, H), zoom=0.9)
    ax.view_init(elev=22, azim=-55)
    ax.set_axis_off()
    ax.set_title(f"Outer size {W:.0f} x {H:.0f} x {D + T:.0f} mm", fontsize=10)
    fig.savefig(png_path, bbox_inches="tight", facecolor="white")


def main():
    OUT.mkdir(exist_ok=True)
    parts, outlines = build_parts()
    pos, sw, sh = layout(parts)
    write_svg(parts, pos, sw, sh, OUT / "speaker_box.svg")
    write_dxf(parts, pos, OUT / "speaker_box.dxf")
    render_sheet(OUT / "speaker_box.svg", OUT / "sheet.png")
    render_3d(parts, outlines, OUT / "assembled.png")
    print(f"outer box: {W:.1f} x {H:.1f} x {D + T:.1f} mm (W x H x D)")
    print(f"internal : {IN_W:.1f} x {IN_H:.1f} x {IN_D:.1f} mm "
          f"= {IN_W * IN_H * IN_D / 1000:.0f} cm3")
    print(f"sheet    : {sw:.0f} x {sh:.0f} mm, {len(parts)} parts")
    print(f"grille   : {len(parts['front'][1]) - 4} holes per speaker")


if __name__ == "__main__":
    main()
