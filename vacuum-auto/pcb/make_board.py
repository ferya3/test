#!/usr/bin/env python3
"""Generates vacuum-auto.kicad_pcb (single-sided, all THT, copper on B.Cu only).
Run with KiCad 7's python:  python3 make_board.py"""
import math, os, sys
import pcbnew
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parts import PARTS, LIB, W, H, RELAY_X, RELAY_Y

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
REF_POS = {"C1": (89.3, 41.5), "C2": (58.5, 37.0), "R1": (54.6, 58.4), "R2": (81.6, 60.5), "R3": (81.6, 57.5),
           "U1": (63.3, 51.8), "U2": (71, 38.2), "RV1": (10.6, 47.6), "PS1": (35, 35), "F1": (16, 62.3),
           "J1": (3.5, 33), "J2": (14.3, 1.2), "J3": (45.5, 1.2), "J4": (76.7, 1.2), "J5": (94.6, 43.3),
           "K1": (16, 18), "K2": (47.2, 18), "K3": (78.4, 18)}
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

JP1 = ((24, 27.8), (60.2, 27.8))      # +5V: K1 coil side -> K2 coil, over OUT1 and OUT2  (insulated wire)
JP2 = ((82.4, 27.8), (90.02, 27.8))   # +5V: over OUT3 to K3 coil / ULN COM               (bare wire)
wire_link("JP1", *JP1[0], *JP1[1], "+5V")
wire_link("JP2", *JP2[0], *JP2[1], "+5V")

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
Y0, Y1 = RELAY_Y, RELAY_Y + 7.5       # relay pin rows

# ---------------- mains: input, fuse, varistor, PSU ----------------
route("AC_N", AC, ("J1", 1), (11, 38), ("RV1", 2), ("PS1", 1))
route("AC_L", AC, ("J1", 2), (5.5, 55), (6, 58.5), (11, 58.5))          # both pins of fuse clip 1
route("AC_LF", AC, (21, 58.5), (26, 58.5), (26, 52), (19.5, 45.5), ("PS1", 2))
route("AC_LF", AC, ("RV1", 1), ("PS1", 2))

# ---------------- mains: relay contacts -> motor terminals (short and straight) ----------------
for i, x in enumerate(RELAY_X, 1):
    j = f"J{i + 1}"
    route(f"M{i}_L", MOT, (x - 20.3, Y1), (x - 20.3, Y0), (j, 1))     # both pins of contact 11
    route(f"M{i}_M", MOT, (x - 25.34, Y1), (x - 25.34, Y0), (j, 2))   # both pins of contact 14

# ---------------- coil drive ----------------
X1, X2, X3 = RELAY_X
route("OUT1", SIG, ("K1", "A2"), (X1, 29), (50, 29), (60, 32.5), ("U2", 16))
route("OUT2", SIG, ("K2", "A1"), (X2 - 5, Y0), (X2 - 5, 29), (63, 31), (64.54, 32.5), ("U2", 15))
route("OUT3", SIG, ("K3", "A1"), (X3 - 5, Y0), (X3 - 5, 29.5), (70, 31.5), (67.08, 33.3), ("U2", 14))
for a, b in ((1, 7), (2, 6), (3, 5)):
    route(f"IN{a}", SIG, ("U2", a), ("U1", b))

# ---------------- +5V ----------------
route("+5V", PWR, ("K1", "A1"), (X1 - 5, Y0), JP1[0], (24, 32), (45, 32), (45, 50), ("PS1", 4))
route("+5V", PWR, ("K2", "A2"), JP1[1], JP2[0])
route("+5V", PWR, ("K3", "A2"), (X3, 27.8), (X3, 34.38), (86, 34.38), ("U2", 9))
route("+5V", PWR, JP2[1], (X3, 27.8))
route("+5V", PWR, ("PS1", 4), (50, 48.5), (54, 48.5), (56, 48.5), (58.5, 48.5), ("U1", 8))
route("+5V", PWR, ("C1", 1), (86, 34.38))
route("+5V", PWR, ("C2", 1), (58.5, 48.5))

# ---------------- GND ----------------
route("GND", PWR, ("PS1", 3), (51, 38.2), (54, 38.2), (58.5, 38.2), (79.78, 38.2), ("U2", 8), (79.78, 44), (79.78, 47.84), ("J5", 3))
route("GND", PWR, (79.78, 47.84), (79.78, 51.8), (69.5, 51.8), ("U1", 4))
route("GND", PWR, ("C1", 2), (86, 44), (79.78, 44))
route("GND", PWR, ("C2", 2), (58.5, 38.2))

# ---------------- MCU I/O ----------------
route("RESET", SIG, ("R1", 2), ("U1", 1))
route("LED", SIG, ("U1", 2), (62, 60.5), ("R2", 1))
route("BTN", SIG, ("U1", 3), (64.54, 57.5), ("R3", 1))
route("LED_EXT", SIG, ("R2", 2), (89.5, 60.5), ("J5", 1))
route("BTN_EXT", SIG, ("R3", 2), (86, 57.5), (89.5, 52.92), ("J5", 2))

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

text("AC IN", 4.5, 31.4, 1.0)
for x, n in zip(RELAY_X, (1, 2, 3)):
    text(f"M{n}", x - 14.8, 3.2, 1.2)
text("! 220V !", 33, 56.5, 1.2)
text("VACUUM AUTO v2", 34, 42, 1.5, pcbnew.B_Cu, mirror=True)   # etched in copper, reads right from below
o = pcbnew.PCB_TEXT(board); o.SetText("LED  BTN  GND"); o.SetPosition(V(84.6, 53)); o.SetLayer(pcbnew.F_SilkS)
o.SetTextSize(S(1.0, 1.0)); o.SetTextThickness(mm(0.15)); o.SetTextAngleDegrees(90); board.Add(o)

board.BuildConnectivity()
pcbnew.SaveBoard(OUT, board)
print("saved", OUT)
