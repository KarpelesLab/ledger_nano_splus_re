#!/usr/bin/env python3
"""Convert hand-drawn trace strokes into KiCad tracks and nets (same workflow as the Nano S).

Draw the copper in a separate layer over the board-aligned photos, then export that layer as a PNG of
the same size as the photo (transparent or black background, strokes in a saturated red):

    pics/trace_front.png  over docs/img/stitched_front_bare.jpg   (front, as seen)
    pics/trace_back.png   over docs/img/stitched_back.jpg         (back, already flipped to the front view)

Both photos are 200 px/mm with the board's top-left corner at pixel (220, 220). Draw one stroke per
trace, roughly the width of the copper, running into the pads and vias it connects to. Strokes that
cross are joined, so leave a gap where two traces only pass near each other.

Each stroke component is skeletonised into polylines, its width measured, its ends snapped to the pads
and vias it touches, and the pads it touches become one net. Vias join the two sides. The net with a
known ground pad is GND; pads with no stroke keep their net from tools/nets_manual.json (or none).
Names: tools/net_names.json ({"REF.PAD": "NAME"}), first match wins.

Writes tools/tracks.json and tools/nets.json, then regenerate with tools/gen_kicad.py.
Check image: docs/img/strokes_{front,back}.jpg.
"""
import json, os, re, sys
import numpy as np
import cv2
from skimage.morphology import skeletonize

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PX, O = 200.0, 220
GND_SEEDS = ["U2.33", "U1.D1"]
LAYERS = {"F": ("pics/trace_front.png", "docs/img/stitched_front_bare.jpg"),
          "B": ("pics/trace_back.png", "docs/img/stitched_back.jpg")}


def red_mask(path, shape):
    im = cv2.imread(path, cv2.IMREAD_UNCHANGED)
    if im.shape[:2] != shape:
        sys.exit("%s is %s, expected %s (export the layer at the photo's size)" % (path, im.shape[:2], shape))
    bgr = im[..., :3].astype(np.int32)
    alpha = im[..., 3] > 64 if im.shape[2] == 4 else np.ones(shape, bool)
    red = (bgr[..., 2] > 140) & (bgr[..., 2] - bgr[..., 1] > 80) & (bgr[..., 2] - bgr[..., 0] > 80)
    return (red & alpha).astype(np.uint8)


def chains(sk):
    pts = set(zip(*np.nonzero(sk)))
    nb = lambda p: [(p[0] + a, p[1] + b) for a in (-1, 0, 1) for b in (-1, 0, 1) if (a or b) and (p[0] + a, p[1] + b) in pts]
    special = {p for p in pts if len(nb(p)) != 2}
    seen, out = set(), []
    for s in (special or ({next(iter(pts))} if pts else set())):
        for n in nb(s):
            if (s, n) in seen:
                continue
            ch = [s, n]; seen |= {(s, n), (n, s)}
            prev, cur = s, n
            while cur not in special:
                nx = [q for q in nb(cur) if q != prev and (cur, q) not in seen]
                if not nx:
                    break
                prev, cur = cur, nx[0]; seen |= {(prev, cur), (cur, prev)}; ch.append(cur)
            out.append(ch)
    return out


def main():
    import pcbnew
    board = pcbnew.LoadBoard(os.path.join(ROOT, "kicad/ledger_nano_splus.kicad_pcb"))
    P = lambda x, y: (int(round((pcbnew.ToMM(x) - 100) * PX + O)), int(round((pcbnew.ToMM(y) - 100) * PX + O)))
    nodes = []
    for fp in board.GetFootprints():
        for pd in fp.Pads():
            polys = {}
            for side, layer in (("F", pcbnew.F_Cu), ("B", pcbnew.B_Cu)):
                if pd.GetLayerSet().Contains(layer):
                    o = pd.GetEffectivePolygon(layer, pcbnew.ERROR_INSIDE).Outline(0)
                    polys[side] = np.array([P(o.CPoint(i).x, o.CPoint(i).y) for i in range(o.PointCount())], np.int32)
            if polys:
                nodes.append(("%s.%s" % (fp.GetReference(), pd.GetNumber()), polys))
    src = open(os.path.join(ROOT, "tools/gen_kicad.py")).read()
    vias = [tuple(map(float, m)) for m in re.findall(r"\(([\d.]+), ([\d.]+)\)", src[src.index("VIAS = ["):src.index("NETS = {}")])]
    nv0 = len(nodes)
    for i, (x, y) in enumerate(vias):
        c = cv2.ellipse2Poly((int(round(x * PX + O)), int(round(y * PX + O))), (50, 50), 0, 0, 360, 20).astype(np.int32)
        nodes.append(("v%d" % i, {"F": c, "B": c}))
    par = list(range(len(nodes)))

    def f(a):
        while par[a] != a:
            par[a] = par[par[a]]; a = par[a]
        return a

    strokes = {}
    for side, (lay, photo) in LAYERS.items():
        lp = os.path.join(ROOT, lay)
        if not os.path.exists(lp):
            continue
        im = cv2.imread(os.path.join(ROOT, photo))
        m = red_mask(lp, im.shape[:2])
        nodemask = np.zeros(m.shape, np.int32)
        for i, (_, polys) in enumerate(nodes):
            if side in polys:
                cv2.fillPoly(nodemask, [polys[side]], i + 1)
        n, lab, st, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
        hit = {}
        sel = (lab > 0) & (nodemask > 0)
        for t, k in set(zip(lab[sel].tolist(), nodemask[sel].tolist())):
            hit.setdefault(t, set()).add(k - 1)
        for t, ks in hit.items():
            ks = sorted(ks)
            for k in ks[1:]:
                par[f(k)] = f(ks[0])
        strokes[side] = (im, m, lab, st, hit)
    idx = {nm: i for i, (nm, _) in enumerate(nodes)}
    for k in GND_SEEDS[1:]:
        par[f(idx[k])] = f(idx[GND_SEEDS[0]])
    names = {}
    if os.path.exists(os.path.join(ROOT, "tools/net_names.json")):
        names = json.load(open(os.path.join(ROOT, "tools/net_names.json")))
    manual = json.load(open(os.path.join(ROOT, "tools/nets_manual.json")))
    padnet_manual = {"%s.%s" % tuple(m): k for k, v in manual.items() for m in v}
    groups = {}
    for i in range(len(nodes)):
        groups.setdefault(f(i), []).append(i)
    netname = {}
    for r, mem in groups.items():
        pads = sorted(nodes[i][0] for i in mem if i < nv0)
        if len(mem) < 2:
            continue
        if r == f(idx[GND_SEEDS[0]]):
            netname[r] = "GND"; continue
        nm = next((names[p] for p in pads if p in names), None) or \
            next((padnet_manual[p] for p in pads if p in padnet_manual), None) or \
            ("N_" + (pads[0] if pads else nodes[mem[0]][0]).replace(".", "_"))
        netname[r] = nm
    nets = {}
    for i in range(nv0):
        nm = netname.get(f(i)) or padnet_manual.get(nodes[i][0])
        if nm:
            nets.setdefault(nm, []).append(nodes[i][0].split(".", 1))
    tracks = []
    rng = np.random.default_rng(5)
    for side, (im, m, lab, st, hit) in strokes.items():
        dist = cv2.distanceTransform(m, cv2.DIST_L2, 5)
        out = im.copy()
        for t in range(1, lab.max() + 1):
            if st[t, cv2.CC_STAT_AREA] < 40:
                continue
            ks = hit.get(t)
            nm = netname.get(f(next(iter(ks)))) if ks else None
            x, y, w, h, _ = st[t]
            sub = lab[y:y + h, x:x + w] == t
            sk = skeletonize(sub)
            wid = round(min(max(float(np.median(dist[y:y + h, x:x + w][sk])) * 2 / PX, 0.1), 0.6), 2) if sk.any() else 0.15
            col = tuple(int(c) for c in rng.integers(80, 256, 3))
            for ch in chains(sk):
                if len(ch) < 6:
                    continue
                arr = np.array([[c + x, r + y] for r, c in ch], np.float32).reshape(-1, 1, 2)
                s = cv2.approxPolyDP(arr, 1.5, False)[:, 0, :]
                pts = [[round(float(px - O) / PX, 3), round(float(py - O) / PX, 3)] for px, py in s]
                tracks.append({"layer": side, "net": nm, "w": wid, "pts": pts})
                cv2.polylines(out, [s.astype(np.int32)], False, col, max(3, int(wid * PX * 0.7)))
            if nm:
                cy, cx = np.argwhere(sub)[len(np.argwhere(sub)) // 2]
                cv2.putText(out, nm, (int(cx + x), int(cy + y)), 0, 0.9, (0, 0, 0), 5)
                cv2.putText(out, nm, (int(cx + x), int(cy + y)), 0, 0.9, (255, 255, 255), 2)
        cv2.imwrite(os.path.join(ROOT, "docs/img/strokes_%s.jpg" % ("front" if side == "F" else "back")),
                    cv2.resize(out, None, fx=0.5, fy=0.5), [cv2.IMWRITE_JPEG_QUALITY, 85])
    json.dump(tracks, open(os.path.join(ROOT, "tools/tracks.json"), "w"))
    json.dump({k: sorted(v) for k, v in sorted(nets.items())}, open(os.path.join(ROOT, "tools/nets.json"), "w"), indent=1)
    print(len(tracks), "track polylines,", len(nets), "nets")


if __name__ == "__main__":
    main()
