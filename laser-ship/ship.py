#!/usr/bin/env python3
"""
Parametric laser-cut sailing ship for balsa wood.

Generates cut sheets (SVG + DXF), a sail template for paper, and preview images.

    pip install shapely ezdxf matplotlib
    python3 ship.py                      # 3 mm balsa, 100 x 300 mm sheets
    python3 ship.py --t 2 --kerf 0.1     # 2 mm balsa
    python3 ship.py --t 3.2 --sheet 100x450 --mast 4

Colours: red (#FF0000) = cut, blue (#0000FF) = engrave / score (low power).
All units are millimetres.
"""
import argparse
import math
import os

from shapely import affinity
from shapely.geometry import LineString, MultiLineString, Point, Polygon, box
from shapely.ops import unary_union
from shapely.prepared import prep

# ----------------------------------------------------------------------------
# Hull definition (fixed model size; material-dependent features use T)
# ----------------------------------------------------------------------------
L = 220.0        # hull length at deck (stern x=0 -> bow x=L)
BMAX = 32.0      # max half-beam
DMAX = 34.0      # max hull depth below deck
KF = 4.0         # keel fin below the hull
POST_H = 10.0    # gap between deck top and rail underside
STATIONS = [None, 30, 60, 90, 120, 150, 175, 197]  # None -> transom (x = T/2)
MASTS = {"mizzen": (45.0, 0.82), "main": (105.0, 1.0), "fore": (162.0, 0.92)}
KEEL_TABS = [16, 36, 75, 96, 135, 154, 186]  # centres of keel tabs through deck
TAB_LEN = 8.0
MAST_ABOVE_DECK = 150.0  # main mast, scaled by the mast factor
MAST_NOTCH = 12.0        # depth of mast socket in keel below deck underside
CRADLE_X = [60.0, 150.0]


def B(x):
    """Deck half-breadth."""
    u = min(max(x / L, 0.0), 1.0)
    if u < 0.45:
        return BMAX * (0.68 + 0.32 * math.sin(math.pi / 2 * u / 0.45))
    v = (u - 0.45) / 0.55
    return BMAX * max(math.cos(math.pi / 2 * v), 0.0) ** 0.75


def D(x):
    """Hull depth below deck."""
    u = min(max(x / L, 0.0), 1.0)
    if u <= 0.4:
        return DMAX * (0.82 + 0.18 * math.sin(math.pi / 2 * u / 0.4))
    v = (u - 0.4) / 0.6
    return DMAX * (1 - v ** 3)


def section_halfwidth(x, z):
    """Half-breadth of hull section at station x, height z (z<=0)."""
    d, b = D(x), B(x)
    p = 3.0 - 1.4 * (x / L)          # boxy at stern, V-ish at bow
    r = min(abs(z) / d, 1.0)
    return b * max(1 - r ** p, 0.0) ** (1 / p)


def x_tip():
    lo, hi = 150.0, L
    for _ in range(60):
        mid = (lo + hi) / 2
        if B(mid) > 2.5:
            lo = mid
        else:
            hi = mid
    return lo


# ----------------------------------------------------------------------------
# Tiny stroke font for engraved labels
# ----------------------------------------------------------------------------
FONT = {
    "0": [[(0, 0), (3, 0), (3, 5), (0, 5), (0, 0)]],
    "1": [[(1.5, 0), (1.5, 5), (0.5, 4)]],
    "2": [[(0, 5), (3, 5), (3, 2.5), (0, 2.5), (0, 0), (3, 0)]],
    "3": [[(0, 5), (3, 5), (3, 0), (0, 0)], [(0, 2.5), (3, 2.5)]],
    "4": [[(0, 5), (0, 2.5), (3, 2.5)], [(3, 5), (3, 0)]],
    "5": [[(3, 5), (0, 5), (0, 2.5), (3, 2.5), (3, 0), (0, 0)]],
    "6": [[(3, 5), (0, 5), (0, 0), (3, 0), (3, 2.5), (0, 2.5)]],
    "7": [[(0, 5), (3, 5), (1, 0)]],
    "8": [[(0, 0), (3, 0), (3, 5), (0, 5), (0, 0)], [(0, 2.5), (3, 2.5)]],
    "9": [[(0, 0), (3, 0), (3, 5), (0, 5), (0, 2.5), (3, 2.5)]],
    ".": [[(1.2, 0), (1.8, 0), (1.8, 0.6), (1.2, 0.6), (1.2, 0)]],
    "B": [[(0, 0), (0, 5), (2.3, 5), (3, 4.3), (3, 3.2), (2.3, 2.5), (0, 2.5)],
          [(2.3, 2.5), (3, 1.8), (3, 0.7), (2.3, 0), (0, 0)]],
    "K": [[(0, 0), (0, 5)], [(3, 5), (0, 2)], [(1.1, 3.1), (3, 0)]],
    "D": [[(0, 0), (0, 5), (2, 5), (3, 4), (3, 1), (2, 0), (0, 0)]],
    "R": [[(0, 0), (0, 5), (3, 5), (3, 2.5), (0, 2.5)], [(1.2, 2.5), (3, 0)]],
    "C": [[(3, 5), (0, 5), (0, 0), (3, 0)]],
    "S": [[(3, 5), (0, 5), (0, 2.5), (3, 2.5), (3, 0), (0, 0)]],
    "T": [[(0, 5), (3, 5)], [(1.5, 5), (1.5, 0)]],
    "M": [[(0, 0), (0, 5), (1.5, 2.5), (3, 5), (3, 0)]],
    "F": [[(3, 5), (0, 5), (0, 0)], [(0, 2.5), (2.2, 2.5)]],
    "Z": [[(0, 5), (3, 5), (0, 0), (3, 0)]],
    "N": [[(0, 0), (0, 5), (3, 0), (3, 5)]],
    "+": [[(0.3, 2.5), (2.7, 2.5)], [(1.5, 1.3), (1.5, 3.7)]],
    "-": [[(0.3, 2.5), (2.7, 2.5)]],
}


def text_lines(s, h):
    """Return list of LineStrings for string s, height h, origin bottom-left."""
    k = h / 5.0
    out = []
    for i, ch in enumerate(s):
        for stroke in FONT.get(ch, []):
            out.append(LineString([((px + 4 * i) * k, py * k) for px, py in stroke]))
    return out


def text_width(s, h):
    return (4 * len(s) - 1) * h / 5.0


def place_label(poly, s, h=4.0):
    """Find a spot inside poly where label fits; returns LineStrings or []."""
    for hh in (h, h * 0.75, h * 0.55):
        w = text_width(s, hh)
        inner = prep(poly.buffer(-0.8))
        minx, miny, maxx, maxy = poly.bounds
        c = poly.representative_point()
        cands = [(c.x, c.y)]
        step = 2.0
        nx = int((maxx - minx) / step)
        ny = int((maxy - miny) / step)
        pts = [(minx + i * step, miny + j * step) for i in range(nx + 1) for j in range(ny + 1)]
        pts.sort(key=lambda p: (p[0] - c.x) ** 2 + (p[1] - c.y) ** 2)
        cands += pts
        for cx, cy in cands:
            bb = box(cx - w / 2, cy - hh / 2, cx + w / 2, cy + hh / 2)
            if inner.contains(bb):
                return [affinity.translate(ln, cx - w / 2, cy - hh / 2) for ln in text_lines(s, hh)]
    return []


# ----------------------------------------------------------------------------
# Parts
# ----------------------------------------------------------------------------
class Part:
    def __init__(self, name, poly, engrave=None, label=None, qty=1):
        self.name = name
        self.poly = poly.buffer(0)
        self.engrave = list(engrave or [])
        self.qty = qty
        if label:
            self.engrave += place_label(self.poly, label)


def station_list(T):
    return [T / 2 if s is None else float(s) for s in STATIONS]


def make_keel(T, fit, mast_d):
    xs = [i * L / 200 for i in range(201)]
    hull = Polygon([(x, -D(x)) for x in xs] + [(L, 0), (0, 0)])
    keel = hull.buffer(KF, resolution=24).intersection(box(0, -100, L + 20, 0))
    # rudder
    d0 = D(0)
    rudder = Polygon([(2, -d0 - KF), (-7, -d0 - KF + 2), (-9, -d0 + 6), (-8, -9), (2, -7)]).buffer(1.2).buffer(-1.2)
    # stem head + bowsprit
    xt = x_tip()
    stem = Polygon([(xt + 0.3, -0.1), (L + 4, -0.1), (L + 6.5, 6), (L + 7, 14), (L + 3, 17), (xt + 0.3, 13)])
    ang = math.radians(18)
    bl, bw = 60.0, 4.5
    bs = Polygon([(0, -bw / 2), (bl, -bw / 2 * 0.6), (bl, bw / 2 * 0.6), (0, bw / 2)])
    bs = affinity.rotate(bs, 18, origin=(0, 0))
    bs = affinity.translate(bs, L + 1, 11)
    tabs = [box(c - TAB_LEN / 2, -0.5, c + TAB_LEN / 2, T) for c in KEEL_TABS]
    keel = unary_union([keel, rudder, stem, bs] + tabs)
    cuts = []
    for s in station_list(T):
        cuts.append(box(s - (T + fit) / 2, -D(s) / 2, s + (T + fit) / 2, T + 1))
    for mx, _ in MASTS.values():
        cuts.append(box(mx - (mast_d + 0.2) / 2, -MAST_NOTCH, mx + (mast_d + 0.2) / 2, T + 1))
    keel = keel.difference(unary_union(cuts))
    return Part("keel", keel, label="K")


def bulkhead_section(x, n=60):
    d = D(x)
    zs = [-d * i / n for i in range(n + 1)]  # 0 -> -d
    right = [(section_halfwidth(x, z), z) for z in zs]
    left = [(-px, pz) for px, pz in reversed(right)]
    return Polygon(right + left)


def make_bulkheads(T, fit):
    parts = []
    for i, s in enumerate(station_list(T)):
        b, d = B(s), D(s)
        sec = bulkhead_section(s)
        pieces = [sec]
        if b >= 12:
            yc = b - 3.5
            top = T + POST_H + T
            for sign in (1, -1):
                pieces.append(box(sign * yc - 1.5, -2, sign * yc + 1.5, top))
        bh = unary_union(pieces)
        bh = bh.difference(box(-(T + fit) / 2, -d - 1, (T + fit) / 2, -d / 2))
        parts.append(Part(f"bulkhead B{i + 1}", bh, label=f"B{i + 1}"))
    return parts


def deck_outline():
    xt = x_tip()
    n = 160
    xs = [xt * i / n for i in range(n + 1)]
    upper = [(x, B(x)) for x in xs]
    lower = [(x, -B(x)) for x in reversed(xs)]
    return Polygon(upper + lower)


def post_slots(T, fit):
    out = []
    for s in station_list(T):
        b = B(s)
        if b >= 12:
            yc = b - 3.5
            for sign in (1, -1):
                out.append(box(s - (T + fit) / 2, sign * yc - (3 + fit) / 2,
                               s + (T + fit) / 2, sign * yc + (3 + fit) / 2))
    return out


def make_deck(T, fit, mast_d):
    deck = deck_outline()
    cuts = post_slots(T, fit)
    for c in KEEL_TABS:
        cuts.append(box(c - (TAB_LEN + fit) / 2, -(T + fit) / 2, c + (TAB_LEN + fit) / 2, (T + fit) / 2))
    for mx, _ in MASTS.values():
        cuts.append(Point(mx, 0).buffer((mast_d + 0.2) / 2, resolution=16))
    cutu = unary_union(cuts)
    deck_cut = deck.difference(cutu)
    # engraving: planks + hatches
    keep = deck.buffer(-1.0).difference(cutu.buffer(1.0))
    hatches = [box(70, -7, 84, 7), box(128, -6, 140, 6)]
    hatch_u = unary_union(hatches)
    lines = []
    y = -BMAX
    while y <= BMAX:
        if abs(y) > 0.5:
            lines.append(LineString([(-5, y), (L + 5, y)]))
        y += 6.0
    eng = []
    region = keep.difference(hatch_u.buffer(1.0))
    for ln in lines:
        g = ln.intersection(region)
        eng += _lines(g)
    for h in hatches:
        eng.append(h.exterior)
        eng.append(h.buffer(-2.0, join_style=2).exterior)
    return Part("deck", deck_cut, engrave=eng, label="D")


def make_rail(T, fit):
    deck = deck_outline()
    ring = deck.difference(deck.buffer(-7.0, join_style=1))
    ring = ring.difference(unary_union(post_slots(T, fit)))
    return Part("rail", ring, label="R")


def make_small(T, fit, mast_d):
    parts = []
    hole = (mast_d + 0.2) / 2
    for i in range(6):
        parts.append(Part("mast collar", Point(0, 0).buffer(5.5, resolution=24).difference(Point(0, 0).buffer(hole, resolution=16))))
    for name, (_, sc) in MASTS.items():
        r = 7.5 * sc
        top = Point(0, 0).buffer(r, resolution=24).intersection(box(-r, -r, r * 0.55, r))
        parts.append(Part(f"top ({name})", top.difference(Point(-1, 0).buffer(hole, resolution=16))))
    return parts


def make_test_comb(T):
    widths = [round(T + d, 2) for d in (-0.4, -0.2, 0.0, 0.2, 0.4)]
    pitch = 12.0
    W = pitch * len(widths) + 4
    comb = box(0, 0, W, 18)
    eng = []
    for i, w in enumerate(widths):
        cx = 4 + pitch * i + pitch / 2 - 2
        comb = comb.difference(box(cx - w / 2, 9, cx + w / 2, 19))
        s = f"{w:.1f}"
        hh = 2.6
        tw = text_width(s, hh)
        eng += [affinity.translate(l, cx - tw / 2, 2.5) for l in text_lines(s, hh)]
    return Part("test comb", comb, engrave=eng)


def make_stand(T, fit):
    parts = []
    zb = -(DMAX + KF) - 12
    tab_y = 14.0
    for k, cx in enumerate(CRADLE_X):
        d = D(cx)
        w = 2 * B(cx) * 0.8
        top = -d * 0.45
        blank = box(-w / 2, zb, w / 2, top)
        cavity = unary_union([bulkhead_section(cx).buffer(0.8),
                              box(-(T / 2 + 0.3), -d - KF, (T / 2 + 0.3), 0)])
        cr = blank.difference(cavity)
        # decorative arch at the bottom
        cr = cr.difference(Point(0, zb).buffer(w * 0.22, resolution=24))
        tabs = [box(sg * tab_y - 4, zb - T, sg * tab_y + 4, zb + 0.5) for sg in (1, -1)]
        cr = unary_union([cr] + tabs)
        parts.append(Part(f"cradle C{k + 1}", cr, label=f"C{k + 1}"))
    x0, x1 = CRADLE_X[0] - 40, CRADLE_X[1] + 40
    base = box(x0, -24, x1, 24)
    base = Polygon(base.buffer(-4).buffer(4, resolution=12).exterior)
    eng = [base.buffer(-3.5, join_style=1).exterior]
    slots = []
    for cx in CRADLE_X:
        for sg in (1, -1):
            slots.append(box(cx - (T + fit) / 2, sg * tab_y - (8 + fit) / 2, cx + (T + fit) / 2, sg * tab_y + (8 + fit) / 2))
    base = base.difference(unary_union(slots))
    parts.append(Part("stand base", base, engrave=eng, label="S"))
    return parts


def _lines(g):
    if g.is_empty:
        return []
    if isinstance(g, LineString):
        return [g]
    if isinstance(g, MultiLineString):
        return list(g.geoms)
    if hasattr(g, "geoms"):
        out = []
        for gg in g.geoms:
            out += _lines(gg)
        return out
    return []


# ----------------------------------------------------------------------------
# Nesting (greedy bottom-left on fixed-size sheets)
# ----------------------------------------------------------------------------
def nest(parts, sw, sh, margin=4.0, gap=3.0, step=1.0):
    sheets = []  # each: list of (part, transform-fn geometry)
    occupied = []
    items = []
    for p in parts:
        for _ in range(p.qty):
            items.append(p)
    items.sort(key=lambda p: -p.poly.area)
    for p in items:
        placed = False
        for si in range(len(sheets) + 1):
            if si == len(sheets):
                sheets.append([])
                occupied.append([])
            res = _try_place(p, occupied[si], sw, sh, margin, gap, step)
            if res:
                geom, eng = res
                sheets[si].append((p, geom, eng))
                occupied[si].append(geom.buffer(gap / 2))
                placed = True
                break
            if not sheets[si]:
                raise SystemExit(f"Part '{p.name}' does not fit on a {sw}x{sh} sheet")
        assert placed
    return sheets


def _try_place(p, occ, sw, sh, margin, gap, step):
    occ_u = unary_union(occ) if occ else None
    occ_p = prep(occ_u) if occ_u is not None else None
    best = None
    for ang in (0, 90, 180, 270):
        g = affinity.rotate(p.poly, ang, origin=(0, 0))
        minx, miny, maxx, maxy = g.bounds
        w, h = maxx - minx, maxy - miny
        if w > sw - 2 * margin or h > sh - 2 * margin:
            continue
        g0 = affinity.translate(g, -minx, -miny)
        gb = g0.buffer(gap / 2)
        x = margin
        while x + w <= sw - margin + 1e-9:
            if best is not None and x > best[0]:
                break
            y = margin
            while y + h <= sh - margin + 1e-9:
                cand = affinity.translate(gb, x, y)
                if occ_p is None or not occ_p.intersects(cand):
                    if best is None or (x, y) < (best[0], best[1]):
                        best = (x, y, ang, minx, miny)
                    break
                y += step
            x += step
    if best is None:
        return None
    x, y, ang, minx, miny = best

    def tf(geom):
        g = affinity.rotate(geom, ang, origin=(0, 0))
        return affinity.translate(g, x - minx, y - miny)

    return tf(p.poly), [tf(e) for e in p.engrave]


# ----------------------------------------------------------------------------
# Writers
# ----------------------------------------------------------------------------
def rings_of(poly):
    polys = [poly] if isinstance(poly, Polygon) else list(poly.geoms)
    out = []
    for pg in polys:
        out.append(list(pg.exterior.coords))
        out += [list(r.coords) for r in pg.interiors]
    return out


def write_svg(path, sw, sh, cut_polys, eng_lines, title):
    def fy(y):
        return sh - y

    out = [f'<?xml version="1.0" encoding="UTF-8"?>',
           f'<svg xmlns="http://www.w3.org/2000/svg" width="{sw}mm" height="{sh}mm" viewBox="0 0 {sw} {sh}">',
           f'<title>{title}</title>',
           '<g id="engrave" fill="none" stroke="#0000FF" stroke-width="0.1">']
    for ln in eng_lines:
        cs = list(ln.coords)
        if len(cs) < 2:
            continue
        d = "M" + " L".join(f"{x:.3f},{fy(y):.3f}" for x, y in cs)
        out.append(f'<path d="{d}"/>')
    out.append('</g>')
    out.append('<g id="cut" fill="none" stroke="#FF0000" stroke-width="0.1">')
    for pg in cut_polys:
        for ring in rings_of(pg):
            d = "M" + " L".join(f"{x:.3f},{fy(y):.3f}" for x, y in ring[:-1]) + " Z"
            out.append(f'<path d="{d}"/>')
    out.append('</g></svg>')
    with open(path, "w") as f:
        f.write("\n".join(out))


def write_dxf(path, cut_polys, eng_lines):
    import ezdxf
    doc = ezdxf.new("R2010", setup=False)
    doc.units = ezdxf.units.MM
    doc.layers.add("CUT", color=1)
    doc.layers.add("ENGRAVE", color=5)
    msp = doc.modelspace()
    for pg in cut_polys:
        for ring in rings_of(pg):
            msp.add_lwpolyline([(x, y) for x, y in ring[:-1]], close=True, dxfattribs={"layer": "CUT", "color": 1})
    for ln in eng_lines:
        cs = list(ln.coords)
        if len(cs) >= 2:
            msp.add_lwpolyline(cs, dxfattribs={"layer": "ENGRAVE", "color": 5})
    doc.saveas(path)


# ----------------------------------------------------------------------------
# Sails (paper / thin card template, A4)
# ----------------------------------------------------------------------------
SAILS = [("course", 50, 60, 32), ("topsail", 40, 50, 28), ("topgallant", 30, 40, 20)]


def sail_shape(top_w, bot_w, h):
    n = 20
    pts = []
    # top edge straight, sides straight, bottom slightly curved upward
    pts.append((-top_w / 2, h))
    pts.append((top_w / 2, h))
    for i in range(n + 1):
        t = i / n
        x = bot_w / 2 - bot_w * t
        y = 3.0 * math.sin(math.pi * t)
        pts.append((x, y))
    return Polygon(pts)


def make_sails(mast_d):
    parts = []
    hole = (mast_d + 0.4) / 2
    for mname, (_, sc) in MASTS.items():
        for sname, tw, bw, h in SAILS:
            s = sail_shape(tw * sc, bw * sc, h * sc)
            s = s.difference(Point(0, h * sc - 4).buffer(hole, resolution=16))
            s = s.difference(Point(0, 8).buffer(hole, resolution=16))
            eng = [LineString([(-tw * sc / 2 + 2, h * sc - 2), (tw * sc / 2 - 2, h * sc - 2)])]
            parts.append(Part(f"sail {mname} {sname}", s, engrave=eng))
    # jibs (triangles, tie with thread)
    for k, (a, b) in enumerate([(52, 40), (44, 32)]):
        tri = Polygon([(0, 0), (a, 0), (0, b)]).buffer(-1.5, join_style=1).buffer(1.5, join_style=1)
        for px, py in [(4, 4), (a - 7, 3.5), (3.5, b - 7)]:
            tri = tri.difference(Point(px, py).buffer(0.9, resolution=12))
        parts.append(Part(f"jib {k + 1}", tri))
    # pennant flags
    for k in range(3):
        fl = Polygon([(0, 0), (0, 10), (34, 5)])
        fl = fl.difference(Point(2.5, 5).buffer(hole, resolution=12))
        parts.append(Part(f"pennant {k + 1}", fl))
    return parts


# ----------------------------------------------------------------------------
# Previews
# ----------------------------------------------------------------------------
def preview_sheets(path, sheets, sw, sh, title):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import PathPatch
    from matplotlib.path import Path as MPath
    n = len(sheets)
    fig, axes = plt.subplots(n, 1, figsize=(sw / 25, (sh / 25 + 0.4) * n))
    if n == 1:
        axes = [axes]
    for i, (ax, sheet) in enumerate(zip(axes, sheets)):
        ax.add_patch(plt.Rectangle((0, 0), sw, sh, fc="#f3e2c0", ec="#b89a63", lw=1))
        for p, g, eng in sheet:
            for pg in ([g] if isinstance(g, Polygon) else g.geoms):
                verts, codes = [], []
                for ring in [pg.exterior] + list(pg.interiors):
                    cs = list(ring.coords)
                    verts += cs
                    codes += [MPath.MOVETO] + [MPath.LINETO] * (len(cs) - 2) + [MPath.CLOSEPOLY]
                ax.add_patch(PathPatch(MPath(verts, codes), fc="#e7c98f", ec="#d00000", lw=0.6))
            for e in eng:
                xs, ys = e.xy
                ax.plot(xs, ys, color="#1f3fbf", lw=0.4)
        ax.set_xlim(-2, sw + 2)
        ax.set_ylim(-2, sh + 2)
        ax.set_aspect("equal")
        ax.axis("off")
        ax.set_title(f"{title} - sheet {i + 1}/{n}  ({sw} x {sh} mm)", fontsize=9)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def preview_3d(path, T, keel, bulkheads, deck, rail, mast_d):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection

    polys, cols = [], []

    def add(poly, fn, color):
        for pg in ([poly] if isinstance(poly, Polygon) else poly.geoms):
            polys.append([fn(x, y) for x, y in pg.exterior.coords])
            cols.append(color)

    wood, dark = "#e2c38c", "#b8935a"
    add(keel.poly, lambda x, y: (x, 0, y), dark)
    for s, bh in zip(station_list(T), bulkheads):
        add(bh.poly, lambda y, z, s=s: (s, y, z), wood)
    add(deck.poly, lambda x, y: (x, y, T), "#d8b276")
    add(rail.poly, lambda x, y: (x, y, T + POST_H + T), dark)
    fig = plt.figure(figsize=(11, 7))
    ax = fig.add_subplot(111, projection="3d")
    ax.add_collection3d(Poly3DCollection(polys, facecolors=cols, edgecolors="#6b4f2a", linewidths=0.3, alpha=0.95))
    # masts + sails
    for mname, (mx, sc) in MASTS.items():
        top = MAST_ABOVE_DECK * sc
        ax.plot([mx, mx], [0, 0], [-MAST_NOTCH, top], color="#5a3d1e", lw=2)
        z = 22 * sc
        for sname, tw, bw, h in SAILS:
            tw, bw, h = tw * sc, bw * sc, h * sc
            bulge = 6 * sc
            verts = [(mx, -tw / 2, z + h), (mx, tw / 2, z + h), (mx + bulge, bw / 2, z), (mx + bulge, -bw / 2, z)]
            ax.add_collection3d(Poly3DCollection([verts], facecolors="#f7f3e8", edgecolors="#9a9080", linewidths=0.5, alpha=0.9))
            z += h + 4 * sc
        ax.plot([mx, mx + 12], [0, 0], [top - 1, top - 4], color="#c0392b", lw=2)
    ax.set_xlim(-10, 285)
    ax.set_ylim(-75, 75)
    ax.set_zlim(-45, 155)
    ax.set_box_aspect((295, 150, 200), zoom=1.35)
    ax.view_init(elev=14, azim=-62)
    ax.axis("off")
    fig.savefig(path, dpi=130, bbox_inches="tight", pad_inches=0.1)
    plt.close(fig)


# ----------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--t", type=float, default=3.0, help="balsa thickness (mm), measure it with a caliper")
    ap.add_argument("--kerf", type=float, default=0.1, help="laser kerf compensation (mm)")
    ap.add_argument("--fit", type=float, default=0.0, help="extra slot clearance (mm), e.g. 0.1 if too tight")
    ap.add_argument("--mast", type=float, default=3.0, help="mast dowel / skewer diameter (mm)")
    ap.add_argument("--sheet", default="300x100", help="sheet size WxH in mm (e.g. 300x100, 450x100)")
    ap.add_argument("--out", default=None, help="output directory")
    a = ap.parse_args()
    sw, sh = (float(v) for v in a.sheet.lower().split("x"))
    if sh > sw:
        sw, sh = sh, sw
    T, fit = a.t, a.fit
    out = a.out or os.path.join(os.path.dirname(os.path.abspath(__file__)), "out", f"{T:g}mm")
    os.makedirs(out, exist_ok=True)

    keel = make_keel(T, fit, a.mast)
    bulkheads = make_bulkheads(T, fit)
    deck = make_deck(T, fit, a.mast)
    rail = make_rail(T, fit)
    parts = [keel, deck, rail] + bulkheads + make_stand(T, fit) + make_small(T, fit, a.mast) + [make_test_comb(T)]

    # kerf compensation (outline grows, holes and slots shrink)
    for p in parts:
        if a.kerf:
            p.poly = p.poly.buffer(a.kerf / 2, join_style=2, mitre_limit=3)

    sheets = nest(parts, sw, sh)
    tag = f"ship_balsa_{T:g}mm"
    for i, sheet in enumerate(sheets):
        cut = [g for _, g, _ in sheet]
        eng = [e for _, _, es in sheet for e in es]
        base = os.path.join(out, f"{tag}_sheet{i + 1}")
        write_svg(base + ".svg", sw, sh, cut, eng, f"Balsa ship {T:g}mm - sheet {i + 1}")
        write_dxf(base + ".dxf", cut, eng)
    preview_sheets(os.path.join(out, f"{tag}_sheets_preview.png"), sheets, sw, sh, f"Balsa {T:g} mm")

    # sails on A4 (paper / card / 0.5-1 mm veneer)
    sails = make_sails(a.mast)
    ss = nest(sails, 297, 210, margin=8, gap=4, step=2)
    for i, sheet in enumerate(ss):
        cut = [g for _, g, _ in sheet]
        eng = [e for _, _, es in sheet for e in es]
        write_svg(os.path.join(out, f"sails_A4_{i + 1}.svg"), 297, 210, cut, eng, "Sails - paper / card")
        write_dxf(os.path.join(out, f"sails_A4_{i + 1}.dxf"), cut, eng)
    preview_sheets(os.path.join(out, "sails_preview.png"), ss, 297, 210, "Sails (paper)")
    preview_3d(os.path.join(out, "assembly_preview.png"), T, keel, bulkheads, deck, rail, a.mast)

    # parts list
    print(f"material {T} mm, kerf {a.kerf}, fit {fit}, mast {a.mast} mm -> {out}")
    print(f"{len(sheets)} balsa sheets of {sw:g} x {sh:g} mm, {len(ss)} sail sheet(s)")
    for i, sheet in enumerate(sheets):
        names = sorted(set(p.name for p, _, _ in sheet))
        print(f"  sheet {i + 1}: " + ", ".join(f"{n} x{sum(1 for p, _, _ in sheet if p.name == n)}" for n in names))
    print("mast lengths (cut from dowel / skewer):")
    for mname, (mx, sc) in MASTS.items():
        above = MAST_ABOVE_DECK * sc
        print(f"  {mname:7s} at x={mx:5.0f}: {above + T + MAST_NOTCH:.0f} mm total ({above:.0f} above deck)")


if __name__ == "__main__":
    main()
