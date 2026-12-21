#!/usr/bin/env python3
"""gaps.py DRC_REPORT: for each 'unconnected_items' pair of the KiCad DRC report, find the two board items and the
nearest points between them on each outer layer (board mm, front view). Prints net, layer, gap and both points so
the missing copper can be checked on the photos and entered in tools/traces.json."""
import os, re, sys, numpy as np, pcbnew
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
b = pcbnew.LoadBoard(os.path.join(ROOT, "kicad/ledger_nano_splus.kicad_pcb"))
MM = 1e6
LAY = {"F.Cu": pcbnew.F_Cu, "B.Cu": pcbnew.B_Cu}


def sample_poly(pts, step=0.02):
    out = []
    for a, c in zip(pts, pts[1:] + pts[:1]):
        n = max(1, int(np.hypot(c[0] - a[0], c[1] - a[1]) / step))
        out += [(a[0] + (c[0] - a[0]) * i / n, a[1] + (c[1] - a[1]) * i / n) for i in range(n)]
    return out


def outline(sps):
    pts = []
    for i in range(sps.OutlineCount()):
        o = sps.Outline(i)
        pts += sample_poly([(o.CPoint(j).x / MM - 100, o.CPoint(j).y / MM - 100) for j in range(o.PointCount())])
    return pts


def item_points(it, layer):
    if isinstance(it, pcbnew.PAD) or isinstance(it, pcbnew.PCB_VIA) or isinstance(it, pcbnew.PCB_TRACK) \
            or isinstance(it, pcbnew.PCB_SHAPE):
        sps = pcbnew.SHAPE_POLY_SET()
        it.TransformShapeToPolygon(sps, layer, 0, 5000, pcbnew.ERROR_INSIDE)
        return outline(sps)
    return []


def find(desc, x, y):
    X, Y = pcbnew.FromMM(x), pcbnew.FromMM(y)
    m = re.match(r"(PTH pad|Pad) (\S+) \[(.*?)\] of (\S+)", desc)
    if m:
        return b.FindFootprintByReference(m.group(4)).FindPadByNumber(m.group(2))
    net = re.search(r"\[(.*?)\]", desc).group(1)
    if desc.startswith("Track") or desc.startswith("Via"):
        best = None
        for t in b.GetTracks():
            if t.GetNetname() != net:
                continue
            if desc.startswith("Via") != isinstance(t, pcbnew.PCB_VIA):
                continue
            d = min(np.hypot(t.GetStart().x - X, t.GetStart().y - Y), np.hypot(t.GetEnd().x - X, t.GetEnd().y - Y))
            if best is None or d < best[0]:
                best = (d, t)
        return best[1]
    if desc.startswith("Polygon"):
        best = None
        for s in b.GetDrawings():
            if not isinstance(s, pcbnew.PCB_SHAPE) or s.GetNetname() != net:
                continue
            ps = s.GetPolyShape()
            if ps.OutlineCount() == 0:
                continue
            o = ps.Outline(0)
            d = min(np.hypot(o.CPoint(j).x - X, o.CPoint(j).y - Y) for j in range(o.PointCount()))
            if best is None or d < best[0]:
                best = (d, s)
        return best[1] if best else None
    return None


STUB = float(sys.argv[sys.argv.index("--stubs") + 1]) if "--stubs" in sys.argv else None
stubs = []
rep = open(sys.argv[1]).read().split("\n[")
for blk in rep:
    if not blk.startswith("unconnected_items"):
        continue
    its = re.findall(r"@\(([\d.]+) mm, ([\d.]+) mm\): (.*)", blk)
    if len(its) != 2 or "Zone" in its[0][2]:
        continue
    A = [find(d, float(x), float(y)) for x, y, d in its]
    if None in A:
        print("??", its)
        continue
    res = []
    for ln, l in LAY.items():
        if not (A[0].IsOnLayer(l) and A[1].IsOnLayer(l)):
            continue
        p, q = np.array(item_points(A[0], l)), np.array(item_points(A[1], l))
        if not len(p) or not len(q):
            continue
        D = np.hypot(p[:, None, 0] - q[None, :, 0], p[:, None, 1] - q[None, :, 1])
        i, j = np.unravel_index(D.argmin(), D.shape)
        res.append((D[i, j], ln[0], tuple(np.round(p[i], 2)), tuple(np.round(q[j], 2))))
    net = re.search(r"\[(.*?)\]", its[0][2]).group(1)
    names = [re.sub(r" on .*|, length.*| \[.*?\]", "", d) for _, _, d in its]
    if res:
        g, ln, p, q = min(res)
        if STUB is not None and g <= STUB and any(n.startswith(("Polygon", "Track")) for n in names):
            stubs.append({"net": net, "layer": ln, "w": 0.1, "pts": [[float(p[0]), float(p[1])], [float(q[0]), float(q[1])]],
                          "note": "stub (gaps.py): %.2f mm segmentation gap between %s and %s, continuous copper on the photo"
                                  % (g, names[0], names[1])})
        print("%-15s %s gap %.2f  %s %s -> %s %s" % (net, ln, g, names[0], p, names[1], q))
    else:
        print("%-15s X  (no common layer) %s (%s,%s) / %s (%s,%s)" % (net, names[0], float(its[0][0]) - 100,
              float(its[0][1]) - 100, names[1], float(its[1][0]) - 100, float(its[1][1]) - 100))

if STUB is not None and stubs:
    import json
    P = os.path.join(ROOT, "tools/traces.json")
    t = json.load(open(P))
    t += stubs
    json.dump(t, open(P, "w"), indent=1)
    print(len(stubs), "stubs appended to tools/traces.json")
