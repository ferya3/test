#!/usr/bin/env python3
"""Generates vacuum-auto.kicad_pcb (single-sided, all THT, copper on B.Cu only).
Run with KiCad 7's python:  python3 make_board.py"""
import math, os, sys
import pcbnew
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parts import PARTS, LIB

W, H = 100, 98                       # board size, mm
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vacuum-auto.kicad_pcb")
mm = pcbnew.FromMM
OX, OY = 98.5, 56                    # board placed mid-page on A4 so the 1:1 PDF prints without clipping
V = lambda x, y: pcbnew.VECTOR2I(mm(x + OX), mm(y + OY))   # board position
S = lambda x, y: pcbnew.VECTOR2I(mm(x), mm(y))             # sizes

board = pcbnew.BOARD()
board.SetCopperLayerCount(2)
ds = board.GetDesignSettings()
nets = {}

def net(name):
    if name not in nets:
        n = pcbnew.NETINFO_ITEM(board, name)
        board.Add(n)
        nets[name] = n
    return nets[name]

fps = {}
REF_POS = {"C1": (13.25, 76), "RV1": (22.5, 24.3), "R1": (44, 76.3), "C2": (40, 62.8), "R2": (49, 81),
           "R3": (58, 81), "J5": (66, 95), "J1": (8.5, 14.8), "PS1": (16.5, 50), "U1": (53.3, 69.8)}
for ref, (lib, name, x, y, rot, val, padnets) in PARTS.items():
    fp = pcbnew.FootprintLoad(LIB + lib + ".pretty", name)
    fp.SetReference(ref); fp.SetValue(val); fp.SetFPID(pcbnew.LIB_ID(lib, name))
    fp.SetPosition(V(x, y)); fp.SetOrientationDegrees(rot)
    fp.Value().SetVisible(False)
    if ref.startswith("H"): fp.Reference().SetVisible(False)
    if ref in REF_POS: fp.Reference().SetPosition(V(*REF_POS[ref])); fp.Reference().SetTextAngleDegrees(0)
    for p in fp.Pads():
        if p.GetNumber() in padnets:
            p.SetNet(net(padnets[p.GetNumber()]))
    if ref in ("U1", "U2"):        # show the IC itself sitting in the socket in the 3D view
        m = pcbnew.FP_3DMODEL()
        m.m_Filename = "${KICAD6_3DMODEL_DIR}/Package_DIP.3dshapes/" + name.replace("_Socket", "") + ".wrl"
        m.m_Offset = pcbnew.VECTOR3D(0, 0, 3.2)
        fp.Models().push_back(m)
    board.Add(fp); fps[ref] = fp

# --- wire links (bare wire on the component side, no copper between pads) ---
def wire_link(ref, x1, y1, x2, y2, netname):
    fp = pcbnew.FOOTPRINT(board)
    fp.SetReference(ref); fp.SetValue("wire link"); fp.SetFPID(pcbnew.LIB_ID("vacuum", "WireLink"))
    fp.SetAttributes(pcbnew.FP_THROUGH_HOLE)
    fp.SetPosition(V(x1, y1))
    for i, (x, y) in enumerate(((x1, y1), (x2, y2)), 1):
        p = pcbnew.PAD(fp)
        p.SetNumber("1"); p.SetShape(pcbnew.PAD_SHAPE_CIRCLE); p.SetAttribute(pcbnew.PAD_ATTRIB_PTH)
        p.SetSize(S(2.0, 2.0)); p.SetDrillSize(S(0.9, 0.9))
        p.SetLayerSet(pcbnew.PAD.PTHMask()); p.SetNet(net(netname))
        fp.Add(p); p.SetPos0(S(x - x1, y - y1)); p.SetPosition(V(x, y))
    ln = pcbnew.FP_SHAPE(fp, pcbnew.SHAPE_T_SEGMENT)
    d = math.hypot(x2 - x1, y2 - y1); ux, uy = (x2 - x1) / d, (y2 - y1) / d
    ln.SetStart(V(x1 + 1.3 * ux, y1 + 1.3 * uy)); ln.SetEnd(V(x2 - 1.3 * ux, y2 - 1.3 * uy)); ln.SetWidth(mm(0.3)); ln.SetLayer(pcbnew.F_SilkS)
    ln.SetLocalCoord(); fp.Add(ln)
    fp.Reference().SetPosition(V((x1 + x2) / 2, (y1 + y2) / 2 - 1.5)); fp.Reference().SetLayer(pcbnew.F_SilkS)
    fp.Value().SetVisible(False)
    board.Add(fp); fps[ref] = fp

wire_link("JP1", 44.5, 44, 67.36, 44, "+5V")       # +5V over OUT1/OUT2/OUT3
wire_link("JP2", 80.05, 41.5, 64.81, 41.5, "OUT3")  # OUT3 over the +5V riser of K2

def pad(ref, num):
    for p in fps[ref].Pads():
        if p.GetNumber() == str(num):
            q = p.GetPosition(); return (pcbnew.ToMM(q.x) - OX, pcbnew.ToMM(q.y) - OY)
    raise KeyError((ref, num))

def route(netname, width, *pts):
    pts = [pad(*p) if isinstance(p[0], str) else p for p in pts]
    for a, b in zip(pts, pts[1:]):
        t = pcbnew.PCB_TRACK(board)
        t.SetStart(V(*a)); t.SetEnd(V(*b)); t.SetWidth(mm(width))
        t.SetLayer(pcbnew.B_Cu); t.SetNet(net(netname)); board.Add(t)

MOT, AC, PWR, SIG = 2.5, 1.0, 1.0, 0.6

# ---------------- mains: input, fuse, varistor, PSU ----------------
route("AC_N", AC, ("J1", 2), (6, 22), (10, 26), ("RV1", 1), ("PS1", 2))
route("AC_L", AC, ("J1", 1), (11, 17), (16, 17))                    # both pins of clip 1
route("AC_LF", AC, (31, 17), (26, 17), (26, 22), (19, 22), ("RV1", 2), ("PS1", 1))

# ---------------- mains: relay contacts -> motor terminals ----------------
for i, (k, j) in enumerate((("K1", "J2"), ("K2", "J3"), ("K3", "J4")), 1):
    cx = pad(k, 1)[0]
    route(f"M{i}_COM", MOT, (k, 1), (j, 2))
    route(f"M{i}_NO", MOT, (k, 3), (cx + 6.05, 12.5), (cx + 5.08, 11), (j, 1))

# ---------------- coil drive ----------------
route("OUT1", SIG, ("K1", 2), (50.05, 47), (52, 49), ("U2", 16))
route("OUT2", SIG, ("K2", 5), (59.05, 45), (54.54, 49), ("U2", 15))
route("OUT3", SIG, ("K3", 5), (80.05, 41.5))
route("OUT3", SIG, (64.81, 41.5), (64.81, 47), (57.08, 50.5), ("U2", 14))
for a, b in ((1, 7), (2, 6), (3, 5)):
    route(f"IN{a}", SIG, ("U2", a), ("U1", b))

# ---------------- +5V ----------------
route("+5V", PWR, ("K2", 2), (71.05, 44), (71.05, 46), (71.05, 48.5), (69.78, 50), ("U2", 9))
route("+5V", PWR, ("K3", 2), (92.05, 46), (71.05, 46))
route("+5V", PWR, (67.36, 44), (71.05, 44))
route("+5V", PWR, ("K1", 5), (38.05, 33), (36, 35), (36, 44), (36, 56), (36, 66), ("C2", 1), ("R1", 1), ("U1", 8))
route("+5V", PWR, (44.5, 44), (36, 44))
route("+5V", PWR, ("PS1", 4), (9, 56), (36, 56))
route("+5V", PWR, ("PS1", 4), (9, 71), ("C1", 1))

# ---------------- GND ----------------
route("GND", PWR, ("PS1", 3), (24, 71), (24, 80), (40, 80), (60.16, 80), (75, 80), (75, 60), ("U2", 8))
route("GND", PWR, ("C1", 2), (24, 71))
route("GND", PWR, ("C2", 2), (40, 80))
route("GND", PWR, ("U1", 4), (60.16, 73.62), (60.16, 80), ("J5", 3))

# ---------------- MCU I/O ----------------
route("RESET", SIG, ("R1", 2), ("U1", 1))
route("LED", SIG, ("U1", 2), ("R2", 1))
route("BTN", SIG, ("U1", 3), ("R3", 1))
route("LED_EXT", SIG, ("R2", 2), (50, 87), ("J5", 1))
route("BTN_EXT", SIG, ("R3", 2), (55.08, 87), ("J5", 2))

# ---------------- outline & text ----------------
for a, b in (((0, 0), (W, 0)), ((W, 0), (W, H)), ((W, H), (0, H)), ((0, H), (0, 0))):
    s = pcbnew.PCB_SHAPE(board, pcbnew.SHAPE_T_SEGMENT)
    s.SetStart(V(*a)); s.SetEnd(V(*b)); s.SetLayer(pcbnew.Edge_Cuts); s.SetWidth(mm(0.1)); board.Add(s)

def text(t, x, y, size=1.2, layer=pcbnew.F_SilkS, mirror=False):
    o = pcbnew.PCB_TEXT(board)
    o.SetText(t); o.SetPosition(V(x, y)); o.SetLayer(layer)
    o.SetTextSize(S(size, size)); o.SetTextThickness(mm(size * 0.15))
    if mirror: o.SetMirrored(True)
    board.Add(o)

text("N", 6, 13.6); text("L", 11.08, 13.6)
for x, n in ((44, 1), (65, 2), (86, 3)):
    text("L", x, 13.6); text(f"M{n}", x + 5.08, 13.6)
text("J5: LED BTN GND", 73.5, 92, 1.0)
text("! 220V !", 12, 22.5, 1.5)
text("VACUUM AUTO v1", 80, 70, 1.6)
text("single-sided / THT", 80, 73, 1.0)
text("VACUUM AUTO v1", 82, 88, 1.6, pcbnew.B_Cu, mirror=True)   # etched in copper, reads right from below

board.BuildConnectivity()
pcbnew.SaveBoard(OUT, board)
print("saved", OUT)
