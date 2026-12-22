#!/usr/bin/env python3
"""snap_tracks.py MOSAIC_DIR [--write] [--only N,N,...]: put the hand-entered traces (tools/traces.json) exactly on the
copper seen in the hi-res photo mosaics (m3_bare.jpg / m3_back.jpg, 300 px/mm, origin pixel 330, front view).

Between each pair of consecutive named points of a trace (pads "REF.PAD" / vias "vN", and the two ends), the hand
polyline only defines a corridor (+/- 0.35 mm). Inside it a least-cost path is searched on a cost map that is cheap
along the middle of a copper lane, moderate on unknown pixels (silkscreen, pads, solder) and very expensive on bare
laminate (isolation gaps). The path is simplified and replaces the hand-placed intermediate points.

A segment whose best path still crosses more than 0.15 mm of bare laminate is NOT changed and is reported: either the
hand route takes a wrong lane (topology to re-read on the photo) or the corridor is too narrow."""
import os, sys, json, re
import numpy as np, cv2, pcbnew
from skimage.graph import MCP_Geometric

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = sys.argv[1]
WRITE = "--write" in sys.argv
ONLY = set(int(x) for x in sys.argv[sys.argv.index("--only") + 1].split(",")) if "--only" in sys.argv else None
P, O, R = 300.0, 330, 100.0          # mosaic px/mm, origin; routing raster px/mm
HALF = 0.40                          # corridor half width, mm

b = pcbnew.LoadBoard(os.path.join(ROOT, "kicad/ledger_nano_splus.kicad_pcb"))
pads = {}
for fp in b.GetFootprints():
    for pd in fp.Pads():
        pads.setdefault("%s.%s" % (fp.GetReference(), pd.GetNumber()),
                        (pcbnew.ToMM(pd.GetPosition().x) - 100, pcbnew.ToMM(pd.GetPosition().y) - 100))
src = open(os.path.join(ROOT, "tools/gen_kicad.py")).read()
VIAS = [tuple(map(float, m)) for m in re.findall(r"\(([\d.]+), ([\d.]+)\)", src[src.index("VIAS = ["):src.index("NETS = {}")])]


def xy(p):
    if isinstance(p, list):
        return tuple(p)
    if re.fullmatch(r"v\d+", p):
        return VIAS[int(p[1:])]
    return pads[p]


def maps(img):
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    v = cv2.GaussianBlur(hsv[..., 2].astype(np.float32), (0, 0), 3)
    bg = cv2.GaussianBlur(v, (0, 0), 42)
    cu = ((v - bg) > 0).astype(np.float32)
    unk = ((hsv[..., 1] < 80) & (hsv[..., 2] > 140)) | ((hsv[..., 0] < 30) & (hsv[..., 1] > 80) & (hsv[..., 2] > 120))
    unk = cv2.dilate(unk.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(np.float32)
    s = R / P
    cu = cv2.resize(cu, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) > 0.5
    unk = cv2.resize(unk, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) > 0.3
    return cu, unk


M = {"F": maps(cv2.imread(os.path.join(D, "m3_bare.jpg"))), "B": maps(cv2.imread(os.path.join(D, "m3_back.jpg")))}
o = O * R / P                         # origin in routing px


OCC = {k: {} for k in M}               # side -> net -> raster of copper already claimed by that net's snapped tracks


def claim(side, net, mm_pts, w):
    cu = M[side][0]
    for n2 in list(OCC[side]) + [net]:
        OCC[side].setdefault(n2, None)
    r = OCC[side].get(net)
    if r is None:
        r = OCC[side][net] = np.zeros(cu.shape, np.uint8)
    pp = np.round(np.array(mm_pts) * R + o).astype(np.int32)
    cv2.polylines(r, [pp], False, 1, max(1, int((w + 0.2) * R)))   # track + clearance to neighbours


def route(side, poly, net):
    cu, unk = M[side]
    pts = np.array(poly, float)
    lo, hi = pts.min(0) - HALF - 0.1, pts.max(0) + HALF + 0.1
    X0, Y0 = int(lo[0] * R + o), int(lo[1] * R + o)
    X1, Y1 = int(hi[0] * R + o) + 1, int(hi[1] * R + o) + 1
    X0, Y0 = max(X0, 0), max(Y0, 0)
    c, u = cu[Y0:Y1, X0:X1], unk[Y0:Y1, X0:X1]
    dt = cv2.distanceTransform(c.astype(np.uint8), cv2.DIST_L2, 3)
    # lanes are ~0.15 mm wide: inside copper farther than 0.12 mm from any edge is a pour, not a lane
    cost = np.where(c, np.where(dt > 0.12 * R, 10.0, 1.0 + 3.0 / (1.0 + dt)), 60.0).astype(np.float64)
    cost[u & ~c] = 8.0
    for n2, r in OCC[side].items():                     # lanes already taken by other nets are walls
        if n2 != net and r is not None:
            cost[r[Y0:Y1, X0:X1] > 0] = np.inf
    cor = np.zeros(c.shape, np.uint8)
    pp = np.round((pts * R + o) - (X0, Y0)).astype(np.int32)
    cv2.polylines(cor, [pp], False, 1, int(2 * HALF * R))
    for q in (pp[0], pp[-1]):
        cv2.circle(cor, tuple(int(v) for v in q), int(0.3 * R), 1, -1)
    cost[cor == 0] = np.inf
    ends = np.zeros(c.shape, np.uint8)
    for q in (pp[0], pp[-1]):                            # own pad/via ends always reachable
        cv2.circle(ends, tuple(int(v) for v in q), int(0.12 * R), 1, -1)
    cost[(ends > 0) & ~np.isfinite(cost)] = 8.0
    s, e = (int(pp[0][1]), int(pp[0][0])), (int(pp[-1][1]), int(pp[-1][0]))
    if not (0 <= s[0] < c.shape[0] and 0 <= s[1] < c.shape[1] and 0 <= e[0] < c.shape[0] and 0 <= e[1] < c.shape[1]):
        return None, 9.9
    m = MCP_Geometric(cost)
    m.find_costs([s], [e])
    try:
        path = np.array(m.traceback(e))
    except ValueError:
        return None, 9.9                      # (row, col)
    # longest run over bare laminate (not copper, not unknown)
    dark = ~c[path[:, 0], path[:, 1]] & ~u[path[:, 0], path[:, 1]]
    run = best = 0
    for d in dark:
        run = run + 1 if d else 0
        best = max(best, run)
    simp = cv2.approxPolyDP(path[:, ::-1].reshape(-1, 1, 2).astype(np.int32), 2.0, False)[:, 0, :]
    mm = [[round((x + X0 - o) / R, 3), round((y + Y0 - o) / R, 3)] for x, y in simp]
    return mm, best / R


traces = json.load(open(os.path.join(ROOT, "tools/traces.json")))
bad = []
padnet = {}
for fp in b.GetFootprints():
    for pd in fp.Pads():
        padnet["%s.%s" % (fp.GetReference(), pd.GetNumber())] = pd
NETOF = json.load(open(os.path.join(ROOT, "tools/nets.json")))
pad_owner = {"%s.%s" % tuple(m): n for n, ms in NETOF.items() for m in ms}
VNET = json.load(open(os.path.join(ROOT, "tools/via_nets.json")))


def seg_d(p, a, b2):
    a, b2, p = np.asarray(a, float), np.asarray(b2, float), np.asarray(p, float)
    d = b2 - a; L = d @ d
    t = 0 if L == 0 else np.clip((p - a) @ d / L, 0, 1)
    return np.hypot(*(p - (a + t * d)))


def obstacles(side, net, skip):
    """other-net copper on this layer as (polyline mm, half width) - tracks of other traces, pads, vias"""
    obs = []
    for j, t2 in enumerate(traces):
        if j == skip or t2["layer"] != side or t2["net"] == net:
            continue
        obs.append(([xy(p) for p in t2["pts"]], t2.get("w", 0.15) / 2))
    lay = pcbnew.F_Cu if side == "F" else pcbnew.B_Cu
    for k, pd in padnet.items():
        if pad_owner.get(k) == net or not pd.IsOnLayer(lay):
            continue
        c = (pcbnew.ToMM(pd.GetPosition().x) - 100, pcbnew.ToMM(pd.GetPosition().y) - 100)
        sz = pd.GetSize(lay)
        obs.append(([c], min(pcbnew.ToMM(sz.x), pcbnew.ToMM(sz.y)) / 2))
    for k, (vx, vy) in enumerate(VIAS):
        if VNET.get("v%d" % k) != net:
            obs.append(([(vx, vy)], 0.2))
    return obs


def clear(path, w, obs, ends):
    """min clearance of a polyline to the obstacles, ignoring 0.3 mm around its own end points"""
    best = 9.9
    pts = np.array(path, float)
    samp = []
    for a, b2 in zip(pts, pts[1:]):
        n = max(1, int(np.hypot(*(b2 - a)) / 0.02))
        samp += [a + (b2 - a) * k / n for k in range(n + 1)]
    samp = [p for p in samp if min(np.hypot(*(p - np.asarray(e))) for e in ends) > 0.3]
    for poly, hw in obs:
        for p in samp:
            if len(poly) == 1:
                d = np.hypot(*(p - np.asarray(poly[0])))
            else:
                d = min(seg_d(p, a, b2) for a, b2 in zip(poly, poly[1:]))
            best = min(best, d - hw - w / 2)
    return best
for i, t in enumerate(traces):
    if ONLY is not None and i not in ONLY:
        continue
    note = t.get("note", "")
    if "stub" in note or "INFERRED" in note or "spoke" in note or t.get("fixed"):
        continue
    pts = t["pts"]
    anchors = [k for k, p in enumerate(pts) if not isinstance(p, list)]
    anchors = sorted(set([0, len(pts) - 1] + anchors))
    new = [pts[0]]
    for a, z in zip(anchors, anchors[1:]):
        seg = [xy(p) for p in pts[a:z + 1]]
        L = sum(np.hypot(*(np.subtract(q, p))) for p, q in zip(seg, seg[1:]))
        if L < 0.25:
            new += pts[a + 1:z + 1]
            continue
        path, dark = route(t["layer"], seg, t["net"])
        if path is not None and dark <= 0.15:
            obs = obstacles(t["layer"], t["net"], i)
            before = clear(seg, t.get("w", 0.15), obs, [seg[0], seg[-1]])
            after = clear(path, t.get("w", 0.15), obs, [seg[0], seg[-1]])
            if after < min(0.06, before):           # snapped route would come closer to other copper: keep the hand one
                bad.append((i, t["net"], t["layer"], pts[a], pts[z], -after))
                new += pts[a + 1:z + 1]
                continue
        if path is None or dark > 0.15:
            bad.append((i, t["net"], t["layer"], pts[a], pts[z], round(dark, 2)))
            new += pts[a + 1:z + 1]
            continue
        new += path[1:-1] + [pts[z]]
        claim(t["layer"], t["net"], path, t.get("w", 0.15))
    t["pts"] = new          # later traces see this one's snapped geometry
for i, net, side, a, z, dark in bad:
    print("KEEP %3d %-14s %s %s -> %s: best path still crosses %.2f mm of bare laminate" % (i, net, side, a, z, dark))
if WRITE:
    json.dump(traces, open(os.path.join(ROOT, "tools/traces.json"), "w"), indent=1)
    print("written")
