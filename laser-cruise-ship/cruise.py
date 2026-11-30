#!/usr/bin/env python3
"""
Glue-free 3D puzzle: modern cruise ship, ~45 cm, laser cut from balsa.

    pip install shapely ezdxf matplotlib
    python3 cruise.py                         # 3 mm balsa, sheets 450 x 100 mm
    python3 cruise.py --t 3.2 --kerf 0.12     # measured thickness / your kerf
    python3 cruise.py --fit 0.1               # looser slots if too tight

Layers / colours:  red #FF0000 = cut,  blue #0000FF = engrave (windows, details;
closed shapes, can be run as "fill"),  green #00A000 = part numbers (optional).
All units are millimetres.

Every part is defined in its own 2D frame plus a 3D placement (origin, U, V);
the thickness runs along N = U x V and the engraved face (laser side) is the
N side, so engravings always end up on the outside of the model.
"""
import argparse
import json
import math
import os

from shapely import affinity
from shapely.geometry import LineString, MultiLineString, Point, Polygon, box
from shapely.ops import unary_union
from shapely.prepared import prep

# ----------------------------------------------------------------------------
# Main dimensions
# ----------------------------------------------------------------------------
HULL_PTS = [(0, 36), (280, 36), (345, 30), (395, 18), (430, 0)]  # starboard outer face (plan)
H = 40.0            # bottom of hull -> top of main deck
LH = 13.0           # height of one superstructure level (plate top to plate top)
EDGE = 2.0          # plates overhang the walls / panels by this much
STATIONS = [None, 60, 120, 180, 240, 280, 345, 395]  # None = transom
TAB = 10.0          # tab length
CLEAR = 1.3         # min. material between two slots / slot and edge

# superstructure: plate outline and the walls underneath it
#   (kind, xs, xe, hw, r)  rounded = elliptic bow end of length r
LEVELS = [
    dict(plate=("round", 20, 330, 36, 30), walls=(22, 298, 33), side="win"),
    dict(plate=("round", 26, 322, 36, 30), walls=(28, 290, 26), side="prom"),
    dict(plate=("round", 32, 314, 35, 28), walls=(34, 284, 33), side="balc"),
    dict(plate=("bridge", 38, 284, 31, 0), walls=(40, 276, 29), side="small"),
    dict(plate=("round", 80, 262, 24, 14), walls=(82, 246, 22), side="glass"),
]
LIFEBOATS_X = [62, 108, 154, 200, 246]


# ----------------------------------------------------------------------------
# Stroke font (labels / numbers)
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
    "A": [[(0, 0), (0, 4), (1, 5), (2, 5), (3, 4), (3, 0)], [(0, 2.5), (3, 2.5)]],
    "B": [[(0, 0), (0, 5), (2.3, 5), (3, 4.3), (3, 3.2), (2.3, 2.5), (0, 2.5)],
          [(2.3, 2.5), (3, 1.8), (3, 0.7), (2.3, 0), (0, 0)]],
    "C": [[(3, 5), (0, 5), (0, 0), (3, 0)]],
    "D": [[(0, 0), (0, 5), (2, 5), (3, 4), (3, 1), (2, 0), (0, 0)]],
    "F": [[(3, 5), (0, 5), (0, 0)], [(0, 2.5), (2.2, 2.5)]],
    "H": [[(0, 0), (0, 5)], [(3, 0), (3, 5)], [(0, 2.5), (3, 2.5)]],
    "L": [[(0, 5), (0, 0), (3, 0)]],
    "M": [[(0, 0), (0, 5), (1.5, 2.5), (3, 5), (3, 0)]],
    "P": [[(0, 0), (0, 5), (3, 5), (3, 2.5), (0, 2.5)]],
    "R": [[(0, 0), (0, 5), (3, 5), (3, 2.5), (0, 2.5)], [(1.2, 2.5), (3, 0)]],
    "S": [[(3, 5), (0, 5), (0, 2.5), (3, 2.5), (3, 0), (0, 0)]],
    "T": [[(0, 5), (3, 5)], [(1.5, 5), (1.5, 0)]],
    "W": [[(0, 5), (0, 0), (1.5, 2), (3, 0), (3, 5)]],
}


def text_lines(s, h):
    k = h / 5.0
    out = []
    for i, ch in enumerate(s):
        for stroke in FONT.get(ch, []):
            out.append(LineString([((px + 4 * i) * k, py * k) for px, py in stroke]))
    return out


def text_width(s, h):
    return (4 * len(s) - 1) * h / 5.0


def place_label(poly, s, h=3.5):
    for hh in (h, h * 0.75, h * 0.55):
        w = text_width(s, hh)
        inner = prep(poly.buffer(-0.7))
        minx, miny, maxx, maxy = poly.bounds
        c = poly.representative_point()
        step = 1.5
        pts = [(minx + i * step, miny + j * step)
               for i in range(int((maxx - minx) / step) + 1) for j in range(int((maxy - miny) / step) + 1)]
        pts.sort(key=lambda p: (p[0] - c.x) ** 2 + (p[1] - c.y) ** 2)
        for cx, cy in [(c.x, c.y)] + pts:
            if inner.contains(box(cx - w / 2, cy - hh / 2, cx + w / 2, cy + hh / 2)):
                return [affinity.translate(ln, cx - w / 2, cy - hh / 2) for ln in text_lines(s, hh)]
    return []


def rect_line(x0, y0, x1, y1):
    return LineString([(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)])


def circle_line(cx, cy, r, n=16):
    return LineString([(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n + 1)])


def _lines(g):
    if g.is_empty:
        return []
    if isinstance(g, LineString):
        return [g]
    if hasattr(g, "geoms"):
        out = []
        for gg in g.geoms:
            out += _lines(gg)
        return out
    return []


# ----------------------------------------------------------------------------
# vector helpers
# ----------------------------------------------------------------------------
def v_add(a, b):
    return tuple(x + y for x, y in zip(a, b))


def v_mul(a, k):
    return tuple(x * k for x in a)


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


# ----------------------------------------------------------------------------
# Parts
# ----------------------------------------------------------------------------
class Part:
    """A flat part: 2D outline in its own frame + placement in 3D."""

    def __init__(self, name, label, poly, origin, U, V, group, engrave=None):
        self.name, self.label, self.group = name, label, group
        self.poly = poly
        self.origin, self.U, self.V = origin, U, V
        self.N = cross(U, V)
        self.engrave = list(engrave or [])
        self.cuts = []      # shapes subtracted at the end (slots)

    def to3d(self, u, v, w):
        return v_add(v_add(v_add(self.origin, v_mul(self.U, u)), v_mul(self.V, v)), v_mul(self.N, w))

    def engrave_final(self):
        keep = self.final().buffer(-0.6)
        out = []
        for e in self.engrave:
            out += _lines(e.intersection(keep))
        return out

    def final(self):
        g = self.poly
        if self.cuts:
            g = g.difference(unary_union(self.cuts))
        return g.buffer(0)


class Plate(Part):
    """Horizontal plate; its frame = plan coordinates; engraved on top."""

    def __init__(self, name, label, poly, z_bottom, group, engrave=None):
        super().__init__(name, label, poly, (0, 0, z_bottom), (1, 0, 0), (0, 1, 0), group, engrave)
        self.slot_geoms = []

    def free(self, slot):
        if not prep(self.poly.buffer(-CLEAR)).contains(slot):
            return False
        g = slot.buffer(CLEAR)
        return not any(g.intersects(s) for s in self.slot_geoms)

    def add_slot(self, slot):
        self.slot_geoms.append(slot)
        self.cuts.append(slot)


class Upright:
    """A vertical part (or a mirrored pair) defined in canonical coords.

    canonical u runs from the stern end (longitudinal) or from -y (transverse),
    v runs upward from the top surface of the plate below.
    """

    def __init__(self, T, name, label, length, height, group, A, B, z_b, side="center",
                 below=None, above=None, profile=None, engrave=None):
        self.T, self.length, self.height = T, length, height
        self.group = group
        self.below, self.above = below, above
        self.profile = profile if profile is not None else box(0, 0, length, height)
        self.engrave = list(engrave or [])
        self.cuts = []
        self.tabs = []  # canonical rects
        # A -> B: outer face line in plan, A at canonical u = 0
        ax, ay = A
        bx, by = B
        L = math.hypot(bx - ax, by - ay)
        d = ((bx - ax) / L, (by - ay) / L, 0.0)
        self.parts_spec = []
        if side == "center":
            # thickness centred on the A-B line; N = d x z
            N = cross(d, (0, 0, 1))
            o = (ax - N[0] * T / 2, ay - N[1] * T / 2, z_b)
            self.parts_spec.append((name, label, o, d, False))
        elif side == "pair":
            # starboard: outer face on A-B (y>0); port mirrored.  N must point outward.
            n_out = (-d[1], d[0], 0.0)
            if n_out[1] < 0:
                n_out = (-n_out[0], -n_out[1], 0.0)
            # starboard: U = -d so that N = U x z points outward
            U = (-d[0], -d[1], 0.0)
            assert abs(cross(U, (0, 0, 1))[1] - n_out[1]) < 1e-9
            Bi = (bx - n_out[0] * T, by - n_out[1] * T, z_b)
            self.parts_spec.append((name + " (starboard)", label + "S", Bi, U, True))
            # port
            Ap = (ax, -ay)
            dp = (d[0], -d[1], 0.0)
            n_out_p = (n_out[0], -n_out[1], 0.0)
            Api = (Ap[0] - n_out_p[0] * T, Ap[1] - n_out_p[1] * T, z_b)
            assert abs(cross(dp, (0, 0, 1))[1] - n_out_p[1]) < 1e-9
            self.parts_spec.append((name + " (port)", label + "P", Api, dp, False))
        elif side == "front":   # transverse, outer face toward +x at x = A[0]
            o = (ax - T, ay, z_b)
            self.parts_spec.append((name, label, o, (0.0, 1.0, 0.0), False))
        elif side == "rear":    # transverse, outer face toward -x at x = A[0]
            o = (ax + T, ay + length, z_b)
            self.parts_spec.append((name, label, o, (0.0, -1.0, 0.0), False))
        elif side == "trans":   # transverse centred on x = A[0]
            o = (ax - T / 2, ay, z_b)
            self.parts_spec.append((name, label, o, (0.0, 1.0, 0.0), False))

    def footprints(self, u0, u1):
        """Plan footprint of canonical span [u0,u1] for every physical copy."""
        out = []
        for _, _, o, U, mir in self.parts_spec:
            N = cross(U, (0, 0, 1))
            pts = []
            for u in ((self.length - u0, self.length - u1) if mir else (u0, u1)):
                for w in (0, self.T):
                    pts.append((o[0] + U[0] * u + N[0] * w, o[1] + U[1] * u + N[1] * w))
            out.append(Polygon(pts).convex_hull)
        return out

    def try_tab(self, c, where, fit, force=False):
        plate = self.below if where == "bottom" else self.above
        u0, u1 = c - TAB / 2, c + TAB / 2
        slots = [f.buffer(fit / 2, join_style=2) for f in self.footprints(u0, u1)]
        if not force and not all(plate.free(s) for s in slots):
            return False
        for s in slots:
            plate.add_slot(s)
        v0, v1 = (-self.T, 0.2) if where == "bottom" else (self.height - 0.2, self.height + self.T)
        self.tabs.append(box(u0, v0, u1, v1))
        return True

    def auto_tabs(self, fit, pitch=40.0, margin=7.0, where=("bottom", "top"), avoid=()):
        span = self.length - 2 * margin - TAB
        if span < 0:
            raise RuntimeError(f"{self.parts_spec[0][0]} too short for tabs")
        n = max(1, int(round(span / pitch)) + 1) if span > 0 else 1
        centers = [self.length / 2] if n == 1 else [margin + TAB / 2 + span * i / (n - 1) for i in range(n)]
        lo, hi = margin + TAB / 2, self.length - margin - TAB / 2
        for wh in where:
            plate = self.below if wh == "bottom" else self.above
            if plate is None:
                continue
            placed = 0
            for c in centers:
                for off in [0] + [s * k for k in range(1, 25) for s in (1, -1)]:
                    cc = c + off
                    if cc < lo or cc > hi:
                        continue
                    if any(abs(cc - a) < TAB / 2 + w for a, w in avoid):
                        continue
                    if self.try_tab(cc, wh, fit):
                        placed += 1
                        break
            if placed == 0:
                raise RuntimeError(f"no {wh} tab fits for {self.parts_spec[0][0]}")

    def build(self):
        shape = unary_union([self.profile] + self.tabs)
        if self.cuts:
            shape = shape.difference(unary_union(self.cuts))
        parts = []
        for name, label, o, U, mir in self.parts_spec:
            g, eng = shape, self.engrave
            if mir:
                g = affinity.scale(g, -1, 1, origin=(self.length / 2, 0))
                eng = [affinity.scale(e, -1, 1, origin=(self.length / 2, 0)) for e in eng]
            parts.append(Part(name, label, g, o, U, (0, 0, 1), self.group, eng))
        return parts


# ----------------------------------------------------------------------------
# Geometry builders
# ----------------------------------------------------------------------------
def hull_outline():
    pts = HULL_PTS
    return Polygon(pts + [(x, -y) for x, y in reversed(pts)][1:-1] + [(pts[0][0], -pts[0][1])]).buffer(0)


def plate_shape(spec):
    kind, xs, xe, hw, r = spec
    c = 3.0
    if kind == "round":
        pts = [(xs + c, -hw)]
        n = 24
        for i in range(n + 1):
            a = math.pi / 2 * i / n
            pts.append((xe - r + r * math.sin(a), -hw * math.cos(a)))
        for i in range(n, -1, -1):
            a = math.pi / 2 * i / n
            pts.append((xe - r + r * math.sin(a), hw * math.cos(a)))
        pts += [(xs + c, hw), (xs, hw - c), (xs, -hw + c)]
        return Polygon(pts)
    if kind == "bridge":
        g = unary_union([box(xs, -hw, xe, hw), box(xe - 14, -38, xe, 38)])
        return g.buffer(-1.5, join_style=1).buffer(1.5, join_style=1)
    raise ValueError(kind)


def window_row(length, v, w, h, pitch, start=6.0, end=None):
    end = length - 6.0 if end is None else end
    out = []
    n = int((end - start - w) // pitch) + 1
    if n < 1:
        return out
    used = (n - 1) * pitch + w
    s0 = start + (end - start - used) / 2
    for i in range(n):
        x = s0 + i * pitch
        out.append(rect_line(x, v - h / 2, x + w, v + h / 2))
    return out


def build(T, fit, kerf):
    parts = []
    hull = hull_outline()
    hull_in = hull.buffer(-T, join_style=2)
    xs_stations = [T / 2 if s is None else float(s) for s in STATIONS]

    # stem: where the last panel's outer line reaches y = T/2
    (x3, y3), (x4, y4) = HULL_PTS[-2], HULL_PTS[-1]
    x_stem = x3 + (x4 - x3) * (y3 - T / 2) / (y3 - y4) + 0.6
    deck_outline = hull.buffer(EDGE, join_style=1).intersection(box(-10, -60, x_stem + 1.2, 60))

    # ---------------- plates ----------------
    bottom = Plate("bottom plate", "BP", deck_outline, 0.0, "hull")
    deck = Plate("main deck", "D0", deck_outline, H - T, "hull")
    z = H
    plates = []
    for i, lv in enumerate(LEVELS):
        p = Plate(f"deck {i + 1}", f"P{i + 1}", plate_shape(lv["plate"]), z + LH - T, f"level{i + 1}")
        plates.append(p)
        z += LH
    below_of = [deck] + plates[:-1]

    # ---------------- fixed items first ----------------
    uprights = []
    # funnel on top deck: three plates side by side
    P5 = plates[4]
    fx0, zf = 100.0, P5.origin[2] + T
    fcent = Polygon([(4, 0), (46, 0), (36, 34), (-2, 30)])
    fside = Polygon([(6, 0), (44, 0), (35.3, 29), (0.6, 25.6)])
    stripe = [LineString([(1.4, 21.6), (37.4, 24.6)]), LineString([(2.2, 17.8), (38.6, 20.6)])]
    fun_c = Upright(T, "funnel centre", "FC", 50, 34, "top", (fx0, 0), (fx0 + 50, 0), zf, "center",
                    below=P5, profile=fcent)
    fun_s = Upright(T, "funnel side", "F", 50, 30, "top", (fx0, 1.5 * T), (fx0 + 50, 1.5 * T), zf, "pair",
                    below=P5, profile=fside, engrave=stripe)
    # pair puts the outer face on y = 1.5T, i.e. the side plates sit at y in [T/2, 3T/2]
    for c in (14.0, 34.0):
        fun_c.try_tab(c, "bottom", fit, force=True)
        fun_s.try_tab(c, "bottom", fit, force=True)
    uprights += [fun_c, fun_s]

    # radar mast on deck 4 + crossbar (half-lap)
    P4 = plates[3]
    zr = P4.origin[2] + T
    rm_prof = Polygon([(0, 0), (16, 0), (11, 26), (5, 26)])
    rm = Upright(T, "radar mast", "RM", 16, 26, "top", (264, 0), (280, 0), zr, "center", below=P4, profile=rm_prof)
    rm.cuts.append(box(8 - (T + fit) / 2, 23.5, 8 + (T + fit) / 2, 30))
    rm.try_tab(8, "bottom", fit, force=True)
    rc_prof = unary_union([box(0, 0, 30, 5), Point(15, 5).buffer(3.2).intersection(box(9, 5, 21, 9))])
    rc = Upright(T, "radar crossbar", "RC", 30, 5, "top", (272, -15), (272, 15), zr + 21, "trans",
                 profile=rc_prof)
    rc.cuts.append(box(15 - (T + fit) / 2, -1, 15 + (T + fit) / 2, 2.5))
    uprights += [rm, rc]

    # fore mast on the main deck
    fm_prof = unary_union([Polygon([(0, 0), (9, 0), (5.5, 24), (3.5, 24)]), box(-3, 17, 12, 19)])
    fm = Upright(T, "fore mast", "FM", 9, 24, "deck", (360, 0), (369, 0), H, "center", below=deck, profile=fm_prof)
    fm.try_tab(4.5, "bottom", fit, force=True)
    uprights.append(fm)

    # ---------------- hull ----------------
    hin = H - 2 * T
    # spine
    spine = Upright(T, "spine (keel)", "SP", x_stem, hin, "hull", (0, 0), (x_stem, 0), T, "center",
                    below=bottom, above=deck)
    for s in xs_stations:
        spine.cuts.append(box(s - (T + fit) / 2, hin / 2, s + (T + fit) / 2, hin + T + 1))
    spine.auto_tabs(fit, pitch=45, margin=6, avoid=[(s, 4.5) for s in xs_stations])
    uprights.append(spine)

    # bulkheads (transverse)
    for i, s in enumerate(xs_stations):
        ys = []
        for xx in (max(s - T / 2, T + 0.05), s + T / 2):
            g = LineString([(xx, -100), (xx, 100)]).intersection(hull_in)
            ys.append(g.bounds[3] if not g.is_empty else 0)
        w = min(ys) - 0.15
        lab = f"B{i + 1}"
        bh = Upright(T, f"bulkhead {lab}" + (" (transom)" if i == 0 else ""), lab, 2 * w, hin, "hull",
                     (s, -w), (s, w), T, "rear" if i == 0 else "trans", below=bottom, above=deck)
        if i == 0:
            # transom: outer face at x = 0 toward the stern
            bh.parts_spec = [(bh.parts_spec[0][0], lab, (T, w, T), (0.0, -1.0, 0.0), False)]
            bh.engrave += window_row(2 * w, hin - 8, 2.4, 2.4, 6, start=8)
            bh.engrave.append(LineString([(0.5, 9), (2 * w - 0.5, 9)]))
        bh.cuts.append(box(w - (T + fit) / 2, -T - 1, w + (T + fit) / 2, hin / 2))
        off = max(w * 0.55, TAB / 2 + T / 2 + 2)
        for wh in ("bottom", "top"):
            for sg in (1, -1):
                if not any(bh.try_tab(w + sg * (off + e), wh, fit) for e in (0, 1, -1, 2, 3, 4)):
                    raise RuntimeError(f"bulkhead {lab} tab")
        uprights.append(bh)

    # hull side panels (straight segments, butt joints at bulkheads)
    segs = list(zip(HULL_PTS[:-1], HULL_PTS[1:]))

    def angle(p, q):
        return math.atan2(q[1] - p[1], q[0] - p[0])

    for k, (a, b) in enumerate(segs):
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        d = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
        t0 = 0.0
        t1 = L
        if k > 0:
            th = abs(angle(a, b) - angle(*segs[k - 1]))
            t0 = T * math.tan(th / 2) + 0.15
        if k < len(segs) - 1:
            th = abs(angle(*segs[k + 1]) - angle(a, b))
            t1 = L - T * math.tan(th / 2) - 0.15
        else:
            # last panel ends where its inner face meets the spine side
            n_in = (d[1], -d[0])  # inward (toward centreline) for starboard bow
            if n_in[1] > 0:
                n_in = (-n_in[0], -n_in[1])
            # inner line: a + n_in*T + t*d ; solve y = T/2
            yi0 = a[1] + n_in[1] * T
            t1 = (T / 2 + 0.2 - yi0) / d[1]
        A = (a[0] + d[0] * t0, a[1] + d[1] * t0)
        B = (a[0] + d[0] * t1, a[1] + d[1] * t1)
        ln = t1 - t0
        eng = [LineString([(0.4, 9), (ln - 0.4, 9)]), LineString([(0.4, 10.6), (ln - 0.4, 10.6)])]
        eng += [circle_line(c, 26.5, 1.1, 12) for c in _portholes(ln, k)]
        if k == 2:
            eng.append(circle_line(ln - 10, 26, 2.2, 16))  # hawse pipe (anchor)
        if k == 3:
            eng.append(circle_line(min(ln * 0.35, ln - 6), 4.5, 2.0, 16))  # bow thruster
        hp = Upright(T, f"hull panel H{k + 1}", f"H{k + 1}", ln, hin, "hull", A, B, T, "pair",
                     below=bottom, above=deck, engrave=eng)
        hp.auto_tabs(fit, pitch=45, margin=6 if ln > 40 else 3)
        uprights.append(hp)

    # ---------------- superstructure walls ----------------
    for i, lv in enumerate(LEVELS):
        lower, upper = below_of[i], plates[i]
        xa, xb, hw = lv["walls"]
        z_b = lower.origin[2] + T
        wh = LH - T
        ln = xb - xa
        eng = _wall_windows(lv["side"], ln, wh)
        sw = Upright(T, f"level {i + 1} side wall", f"W{i + 1}", ln, wh, f"level{i + 1}",
                     (xa, hw), (xb, hw), z_b, "pair", below=lower, above=upper, engrave=eng)
        sw.auto_tabs(fit, pitch=42, margin=7)
        inner = hw - T - 0.1
        fe = (window_row(2 * inner, 5.8, 3.4, 4.2, 4.6, start=3, end=2 * inner - 3) if i == 3
              else window_row(2 * inner, 5, 4, 4.5, 7.5, start=4))
        fw = Upright(T, f"level {i + 1} front wall", f"W{i + 1}F", 2 * inner, wh, f"level{i + 1}",
                     (xb, -inner), (xb, inner), z_b, "front", below=lower, above=upper, engrave=fe)
        fw.auto_tabs(fit, pitch=max(2 * inner - 24, 10), margin=8)
        re = window_row(2 * inner, 5, 4, 4.5, 9, start=6)
        rw = Upright(T, f"level {i + 1} rear wall", f"W{i + 1}R", 2 * inner, wh, f"level{i + 1}",
                     (xa, -inner), (xa, inner), z_b, "rear", below=lower, above=upper, engrave=re)
        rw.auto_tabs(fit, pitch=max(2 * inner - 24, 10), margin=8)
        uprights += [sw, fw, rw]

    # lifeboats on deck 1, under the overhang of deck 2
    P1 = plates[0]
    lb_prof = unary_union([Polygon([(2, 0), (24, 0), (28, 4), (27.5, 5.5), (0.5, 5.5), (0, 3)]),
                           Polygon([(4, 5), (24, 5), (22, 8.6), (6, 8.6)])])
    lb_eng = [LineString([(1.5, 3.2), (26.5, 3.2)])] + window_row(28, 6.9, 2.0, 1.6, 3.4, start=7, end=21)
    for j, x0 in enumerate(LIFEBOATS_X):
        ok = False
        for dx in [0, 3, -3, 6, -6, 9, -9, 12, -12]:
            lb = Upright(T, f"lifeboat {j + 1}", f"L{j + 1}", 28, 8.6, "level2",
                         (x0 + dx, 32.5), (x0 + dx + 28, 32.5), P1.origin[2] + T, "pair",
                         below=P1, profile=lb_prof, engrave=lb_eng)
            for c in (14, 10, 18, 8, 20):
                if lb.try_tab(c, "bottom", fit):
                    ok = True
                    break
            if ok:
                uprights.append(lb)
                break
        if not ok:
            raise RuntimeError("lifeboat could not be placed")

    # ---------------- plate engraving ----------------
    # foredeck: windlasses, bollards, breakwater line
    for sy in (1, -1):
        deck.engrave += [circle_line(388, sy * 8, 3.2, 20), circle_line(388, sy * 8, 1.4, 12)]
        for bx in (366, 410):
            deck.engrave.append(circle_line(bx, sy * (25 if bx < 400 else 11), 1.2, 10))
        for bx in (8, 14):
            deck.engrave.append(circle_line(bx, sy * 30, 1.2, 10))
    deck.engrave.append(LineString([(318, -30), (330, -14), (334, 0), (330, 14), (318, 30)]))
    deck.engrave.append(circle_line(4 + 6, 0, 3, 16))
    # pool + jacuzzis on deck 4 (aft, open air)
    P4.engrave += [rect_line(48, -11, 74, 11), rect_line(50, -9, 72, 9),
                   circle_line(44, 18, 3, 16), circle_line(44, -18, 3, 16)]
    # running track + pool on top deck
    P5.engrave += [_lines(P5.poly.buffer(-3.2).exterior)[0], rect_line(176, -7, 204, 7), rect_line(178, -5, 202, 5)]
    # helipad style H on bow of deck 1? keep clean: deck chairs rows aft on deck 3
    P3 = plates[2]
    for yy in (-30, -24, 24, 30):
        P3.engrave.append(LineString([(34, yy), (38, yy)]))

    # ---------------- assemble parts ----------------
    allplates = [bottom, deck] + plates
    for u in uprights:
        parts += u.build()
    parts = allplates + parts
    return parts, dict(x_stem=x_stem)


def _portholes(ln, k):
    if k == 0:
        return [6 + 6 * i for i in range(int((ln - 12) // 6) + 1)]
    n = int((ln - 14) // 6) + 1
    if k == 3:
        n = max(0, int((ln - 20) // 6) + 1)
    return [7 + 6 * i for i in range(n)]


def _wall_windows(kind, ln, h):
    eng = []
    if kind == "win":
        eng += window_row(ln, 5, 4, 5, 7.5)
    elif kind == "prom":
        eng += window_row(ln, 5, 10, 5.5, 13)
    elif kind == "balc":
        n = int((ln - 8) // 6)
        s0 = (ln - 6 * n) / 2
        for i in range(n + 1):
            eng.append(LineString([(s0 + 6 * i, 0.8), (s0 + 6 * i, h - 0.8)]))
        eng.append(LineString([(s0, 3.6), (s0 + 6 * n, 3.6)]))
        eng += window_row(ln, 6.9, 3.6, 3.4, 6, start=s0 + 1.2, end=s0 + 6 * n - 1.2)
    elif kind == "small":
        eng += window_row(ln, 5, 3, 4, 6)
    elif kind == "glass":
        eng += window_row(ln, 5, 12, 6.5, 14)
    return eng


# ----------------------------------------------------------------------------
# Test comb
# ----------------------------------------------------------------------------
def test_comb(T):
    widths = [round(T + d, 2) for d in (-0.4, -0.2, 0.0, 0.2, 0.4)]
    pitch = 12.0
    W = pitch * len(widths) + 4
    comb = box(0, 0, W, 18)
    eng = []
    for i, w in enumerate(widths):
        cx = 4 + pitch * i + pitch / 2 - 2
        comb = comb.difference(box(cx - w / 2, 9, cx + w / 2, 19))
        s = f"{w:.1f}"
        tw = text_width(s, 2.6)
        eng += [affinity.translate(l, cx - tw / 2, 2.5) for l in text_lines(s, 2.6)]
    return Part("test comb", "", comb, (0, 0, 0), (1, 0, 0), (0, 1, 0), "test", eng)


# ----------------------------------------------------------------------------
# Nesting
# ----------------------------------------------------------------------------
def nest(items, sw, sh, margin=4.0, gap=2.5, step=1.5):
    """items: list of (part, poly, engrave, labels). Greedy bottom-left fill."""
    sheets, occ = [], []
    order = sorted(items, key=lambda it: -(it[1].bounds[2] - it[1].bounds[0]) * (it[1].bounds[3] - it[1].bounds[1]))
    for it in order:
        for si in range(len(sheets) + 1):
            if si == len(sheets):
                sheets.append([])
                occ.append([])
            res = _place(it, occ[si], sw, sh, margin, gap, step)
            if res:
                sheets[si].append(res)
                occ[si].append(res[1].buffer(gap / 2))
                break
            if not sheets[si]:
                raise SystemExit(f"part '{it[0].name}' does not fit on {sw} x {sh}")
    return sheets


def _place(it, occ, sw, sh, margin, gap, step):
    part, poly, eng, labs = it
    occ_u = prep(unary_union(occ)) if occ else None
    best = None
    for ang in (0, 90, 180, 270):
        g = affinity.rotate(poly, ang, origin=(0, 0))
        minx, miny, maxx, maxy = g.bounds
        w, h = maxx - minx, maxy - miny
        if w > sw - 2 * margin or h > sh - 2 * margin:
            continue
        gb = affinity.translate(g, -minx, -miny).buffer(gap / 2, resolution=4)
        x = margin
        while x + w <= sw - margin + 1e-9:
            if best is not None and x > best[0]:
                break
            y = margin
            while y + h <= sh - margin + 1e-9:
                if occ_u is None or not occ_u.intersects(affinity.translate(gb, x, y)):
                    if best is None or (x, y) < (best[0], best[1]):
                        best = (x, y, ang, minx, miny)
                    break
                y += step
            x += step
    if best is None:
        return None
    x, y, ang, minx, miny = best

    def tf(geom):
        return affinity.translate(affinity.rotate(geom, ang, origin=(0, 0)), x - minx, y - miny)

    return (part, tf(poly), [tf(e) for e in eng], [tf(e) for e in labs])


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


def write_svg(path, sw, sh, sheet, title):
    def path_d(cs, close):
        d = "M" + " L".join(f"{x:.3f},{sh - y:.3f}" for x, y in (cs[:-1] if close else cs))
        return d + (" Z" if close else "")

    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           f'<svg xmlns="http://www.w3.org/2000/svg" width="{sw:g}mm" height="{sh:g}mm" viewBox="0 0 {sw:g} {sh:g}">',
           f"<title>{title}</title>",
           '<g id="engrave" fill="none" stroke="#0000FF" stroke-width="0.1">']
    for _, _, eng, _ in sheet:
        for ln in eng:
            cs = list(ln.coords)
            if len(cs) >= 2:
                closed = cs[0] == cs[-1] and len(cs) > 3
                out.append(f'<path d="{path_d(cs, closed)}"/>')
    out.append("</g>")
    out.append('<g id="labels" fill="none" stroke="#00A000" stroke-width="0.1">')
    for _, _, _, labs in sheet:
        for ln in labs:
            out.append(f'<path d="{path_d(list(ln.coords), False)}"/>')
    out.append("</g>")
    out.append('<g id="cut" fill="none" stroke="#FF0000" stroke-width="0.1">')
    for _, g, _, _ in sheet:
        for ring in rings_of(g):
            out.append(f'<path d="{path_d(ring, True)}"/>')
    out.append("</g></svg>")
    with open(path, "w") as f:
        f.write("\n".join(out))


def write_dxf(path, sheet):
    import ezdxf
    doc = ezdxf.new("R2010", setup=False)
    doc.units = ezdxf.units.MM
    doc.layers.add("CUT", color=1)
    doc.layers.add("ENGRAVE", color=5)
    doc.layers.add("LABELS", color=3)
    msp = doc.modelspace()
    for _, g, eng, labs in sheet:
        for ring in rings_of(g):
            msp.add_lwpolyline(ring[:-1], close=True, dxfattribs={"layer": "CUT", "color": 1})
        for ln in eng:
            msp.add_lwpolyline(list(ln.coords), dxfattribs={"layer": "ENGRAVE", "color": 5})
        for ln in labs:
            msp.add_lwpolyline(list(ln.coords), dxfattribs={"layer": "LABELS", "color": 3})
    doc.saveas(path)


def preview_sheets(path, sheets, sw, sh, title):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import PathPatch
    from matplotlib.path import Path as MPath
    n = len(sheets)
    fig, axes = plt.subplots(n, 1, figsize=(sw / 30, (sh / 30 + 0.35) * n))
    axes = [axes] if n == 1 else axes
    for i, (ax, sheet) in enumerate(zip(axes, sheets)):
        ax.add_patch(plt.Rectangle((0, 0), sw, sh, fc="#f4e6c8", ec="#b89a63", lw=1))
        for _, g, eng, labs in sheet:
            for pg in ([g] if isinstance(g, Polygon) else g.geoms):
                verts, codes = [], []
                for ring in [pg.exterior] + list(pg.interiors):
                    cs = list(ring.coords)
                    verts += cs
                    codes += [MPath.MOVETO] + [MPath.LINETO] * (len(cs) - 2) + [MPath.CLOSEPOLY]
                ax.add_patch(PathPatch(MPath(verts, codes), fc="#e6c78e", ec="#d00000", lw=0.5))
            for e in eng:
                xs, ys = e.xy
                ax.plot(xs, ys, color="#1f3fbf", lw=0.35)
            for e in labs:
                xs, ys = e.xy
                ax.plot(xs, ys, color="#008a00", lw=0.5)
        ax.set_xlim(-2, sw + 2)
        ax.set_ylim(-2, sh + 2)
        ax.set_aspect("equal")
        ax.axis("off")
        ax.set_title(f"{title} - sheet {i + 1}/{n}", fontsize=8)
    fig.tight_layout()
    fig.savefig(path, dpi=140)
    plt.close(fig)


def export_model(path, parts, T):
    """JSON for the 3D viewer: every part's 2D shape + placement."""
    data = []
    for p in parts:
        if p.group == "test":
            continue
        g = p.final()
        polys = [g] if isinstance(g, Polygon) else list(g.geoms)
        shapes = []
        for pg in polys:
            shapes.append({"outer": [[round(x, 3), round(y, 3)] for x, y in pg.exterior.coords[:-1]],
                           "holes": [[[round(x, 3), round(y, 3)] for x, y in r.coords[:-1]] for r in pg.interiors]})
        data.append({"name": p.name, "label": p.label, "group": p.group,
                     "o": [round(v, 4) for v in p.origin], "u": list(p.U), "v": list(p.V),
                     "shapes": shapes,
                     "engrave": [[[round(x, 3), round(y, 3)] for x, y in e.coords] for e in p.engrave_final()]})
    with open(path, "w") as f:
        json.dump({"t": T, "parts": data}, f, separators=(",", ":"))


# ----------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--t", type=float, default=3.0, help="balsa thickness in mm (measure it)")
    ap.add_argument("--kerf", type=float, default=0.1, help="laser kerf compensation in mm")
    ap.add_argument("--fit", type=float, default=0.0, help="extra slot clearance in mm (0.1 = looser)")
    ap.add_argument("--sheet", default="450x100", help="sheet / bed size WxH in mm")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    sw, sh = sorted((float(v) for v in a.sheet.lower().split("x")), reverse=True)
    T = a.t
    out = a.out or os.path.join(os.path.dirname(os.path.abspath(__file__)), "out", f"{T:g}mm")
    os.makedirs(out, exist_ok=True)

    parts, info = build(T, a.fit, a.kerf)
    parts.append(test_comb(T))

    items = []
    for p in parts:
        g = p.final()
        if a.kerf:
            g = g.buffer(a.kerf / 2, join_style=2, mitre_limit=3)
        labs = place_label(p.final(), p.label) if p.label else []
        items.append((p, g, p.engrave_final(), labs))
    sheets = nest(items, sw, sh)

    tag = f"cruise_ship_balsa_{T:g}mm"
    for i, sheet in enumerate(sheets):
        base = os.path.join(out, f"{tag}_sheet{i + 1}")
        write_svg(base + ".svg", sw, sh, sheet, f"Cruise ship {T:g} mm - sheet {i + 1}")
        write_dxf(base + ".dxf", sheet)
    preview_sheets(os.path.join(out, f"{tag}_sheets_preview.png"), sheets, sw, sh, f"Balsa {T:g} mm, {sw:g} x {sh:g} mm")
    export_model(os.path.join(out, "model.json"), parts, T)

    print(f"material {T} mm, kerf {a.kerf}, fit {a.fit} -> {out}")
    print(f"{len(parts) - 1} parts on {len(sheets)} sheets of {sw:g} x {sh:g} mm")
    bb = unary_union([p.final() for p in parts if p.group == "hull" and p.label in ("D0",)]).bounds
    print(f"hull length {bb[2] - bb[0]:.0f} mm, beam {bb[3] - bb[1]:.0f} mm")
    for i, sheet in enumerate(sheets):
        print(f"  sheet {i + 1}: " + " ".join(sorted(p.label or p.name for p, _, _, _ in sheet)))


if __name__ == "__main__":
    main()
