#!/usr/bin/env python3
"""Extra checks KiCad's DRC can't do for this board:
 1. connectivity, treating each wire link (JP*) as a real connection;
 2. creepage on the bottom copper: mains vs mains, mains vs low voltage."""
import itertools, math, os, sys
import pcbnew

b = pcbnew.LoadBoard(sys.argv[1] if len(sys.argv) > 1 else
                     os.path.join(os.path.dirname(os.path.abspath(__file__)), "vacuum-auto.kicad_pcb"))
mm = pcbnew.ToMM
MAINS = lambda n: n.startswith(("AC_", "M1_", "M2_", "M3_", "NC"))

items = []   # (net, kind, geometry, radius)
for fp in b.GetFootprints():
    for p in fp.Pads():
        if not p.IsOnLayer(pcbnew.B_Cu): continue
        n = p.GetNetname()
        if not n:
            if fp.GetReference().startswith("K") and p.GetNumber() == "4": n = "NC_" + fp.GetReference()
            elif p.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH: continue
            else: n = f"nc:{fp.GetReference()}.{p.GetNumber()}"
        c = p.GetPosition(); s = p.GetSize()
        items.append((n, f"{fp.GetReference()}.{p.GetNumber()}", ((mm(c.x), mm(c.y)),) * 2, max(mm(s.x), mm(s.y)) / 2))
for t in b.GetTracks():
    a, e = t.GetStart(), t.GetEnd()
    items.append((t.GetNetname(), "track", ((mm(a.x), mm(a.y)), (mm(e.x), mm(e.y))), mm(t.GetWidth()) / 2))

def pt_seg(p, a, b):
    ax, ay = a; bx, by = b; px, py = p
    dx, dy = bx - ax, by - ay; L = dx * dx + dy * dy
    u = 0 if L == 0 else max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / L))
    return math.hypot(px - ax - u * dx, py - ay - u * dy)

def seg_seg(a, b):
    return min(pt_seg(a[0], *b), pt_seg(a[1], *b), pt_seg(b[0], *a), pt_seg(b[1], *a))

# --- 1. connectivity (union-find over touching copper of the same net + wire links) ---
par = list(range(len(items)))
def find(i):
    while par[i] != i: par[i] = par[par[i]]; i = par[i]
    return i
for i, j in itertools.combinations(range(len(items)), 2):
    if items[i][0] == items[j][0] and seg_seg(items[i][2], items[j][2]) <= items[i][3] + items[j][3] - 0.01:
        par[find(i)] = find(j)
jp = [i for i, it in enumerate(items) if it[1].startswith("JP")]
for i, j in itertools.combinations(jp, 2):
    if items[i][1] == items[j][1] and items[i][0] == items[j][0]: par[find(i)] = find(j)
ok = True
for n in sorted({it[0] for it in items if not it[0].startswith(("nc:", "NC_"))}):
    groups = {find(i) for i, it in enumerate(items) if it[0] == n}
    pads = [it[1] for it in items if it[0] == n and it[1] != "track"]
    print(f"  {'OK ' if len(groups) == 1 else 'BROKEN'} {n:8s} {len(pads)} pads")
    ok &= len(groups) == 1

# --- 2. spacing ---
worst = {}
for i, j in itertools.combinations(range(len(items)), 2):
    a, b2 = items[i], items[j]
    if a[0] == b2[0]: continue
    cls = {MAINS(a[0]), MAINS(b2[0])}
    key = "mains-mains" if cls == {True} else "mains-LV" if cls == {True, False} else "LV-LV"
    d = seg_seg(a[2], b2[2]) - a[3] - b2[3]
    if key not in worst or d < worst[key][0]: worst[key] = (d, a[0], a[1], b2[0], b2[1])
LIMIT = {"mains-mains": 2.4, "mains-LV": 3.0, "LV-LV": 0.4}
print("\nminimum copper spacing (bottom layer):")
for k in ("mains-mains", "mains-LV", "LV-LV"):
    d, n1, w1, n2, w2 = worst[k]
    good = d >= LIMIT[k]; ok &= good
    print(f"  {'OK ' if good else 'LOW'} {k:12s} {d:5.2f} mm  (need >= {LIMIT[k]})  between {n1} [{w1}] and {n2} [{w2}]")
print("\nALL CHECKS PASSED" if ok else "\nCHECK FAILED"); sys.exit(0 if ok else 1)
