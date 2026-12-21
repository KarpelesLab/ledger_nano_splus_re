#!/usr/bin/env python3
"""Lane (trace) extraction by endpoints, from the 300 px/mm sharpest-pixel mosaics.

    HIRES=<dir> lanes.py [F|B] [x0 y0 x1 y1]

Copper islands come from trace_nets.copper_mask (scale 1.5). An island is a *lane* when it is long and thin
(skeleton length >> width). Lanes stop short of the pads/vias they connect, separated by the dark solder-mask
ring, so passing near a via proves nothing; instead each skeleton END POINT is snapped to the nearest pad or
via within SNAP mm. A lane whose two ends snap to two different nodes is a connection. Prints
"side node_a node_b length_mm width_mm" and writes <dir>/lanes_<side>.json with the skeleton polylines.
"""
import json, os, re, sys
import numpy as np
import cv2
from skimage.morphology import skeletonize

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HI = os.environ["HIRES"]
PX, O = 300.0, 330
SNAP = float(os.environ.get("SNAP", "0.32"))


def main():
    import pcbnew, importlib.util
    spec = importlib.util.spec_from_file_location("tn", os.path.join(ROOT, "tools/trace_nets.py"))
    tn = importlib.util.module_from_spec(spec); spec.loader.exec_module(tn)
    b = pcbnew.LoadBoard(os.path.join(ROOT, "kicad/ledger_nano_splus.kicad_pcb"))
    src = open(os.path.join(ROOT, "tools/gen_kicad.py")).read()
    vias = [tuple(map(float, m)) for m in re.findall(r"\(([\d.]+), ([\d.]+)\)", src[src.index("VIAS = ["):src.index("NETS = {}")])]
    sides = sys.argv[1] if len(sys.argv) > 1 else "FB"
    box = list(map(float, sys.argv[2:6])) if len(sys.argv) >= 6 else None
    for side in sides:
        layer = pcbnew.F_Cu if side == "F" else pcbnew.B_Cu
        nodes = []   # (name, polygon px)
        for fp in b.GetFootprints():
            for pd in fp.Pads():
                if pd.GetLayerSet().Contains(layer):
                    o = pd.GetEffectivePolygon(layer, pcbnew.ERROR_INSIDE).Outline(0)
                    nodes.append(("%s.%s" % (fp.GetReference(), pd.GetNumber()),
                                  np.array([((pcbnew.ToMM(o.CPoint(i).x) - 100) * PX + O, (pcbnew.ToMM(o.CPoint(i).y) - 100) * PX + O)
                                            for i in range(o.PointCount())], np.float32)))
        for i, (x, y) in enumerate(vias):
            nodes.append(("v%d" % i, cv2.ellipse2Poly((int(x * PX + O), int(y * PX + O)), (75, 75), 0, 0, 360, 15).astype(np.float32)))
        _, cu, _ = tn.copper_mask(os.path.join(HI, "m3_%s.jpg" % ("bare" if side == "F" else "back")), scale=1.5)
        nm = np.zeros(cu.shape, np.uint8)
        for _, p in nodes:
            cv2.fillPoly(nm, [p.astype(np.int32)], 1)
        cu[nm > 0] = 0
        n, lab, st, _ = cv2.connectedComponentsWithStats(cu, connectivity=4)
        dist = cv2.distanceTransform(cu, cv2.DIST_L2, 5)
        out = []
        for t in range(1, n):
            x, y, w, h, a = st[t]
            if a < 1500 or a > 400000:
                continue
            if box:
                cx, cy = (x + w / 2 - O) / PX, (y + h / 2 - O) / PX
                if not (box[0] <= cx <= box[2] and box[1] <= cy <= box[3]):
                    continue
            m = lab[y:y + h, x:x + w] == t
            sk = skeletonize(m)
            L = int(sk.sum())
            wid = float(np.median(dist[y:y + h, x:x + w][sk])) * 2 if L else 0
            if L < 40 or wid <= 0 or L < 6 * wid or a > 2.2 * L * wid:   # not lane-shaped
                continue
            ys, xs = np.nonzero(sk)
            pts = set(zip(ys.tolist(), xs.tolist()))
            ends = [(yy, xx) for yy, xx in pts if sum((yy + dy, xx + dx) in pts for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx) == 1]
            snapped = []
            for yy, xx in ends:
                X, Y = xx + x, yy + y
                best, bd = None, 1e9
                for name, poly in nodes:
                    d = -cv2.pointPolygonTest(poly.reshape(-1, 1, 2), (float(X), float(Y)), True)
                    if d < bd:
                        best, bd = name, d
                if bd / PX <= SNAP:
                    snapped.append(best)
            snapped = sorted(set(snapped))
            if len(snapped) >= 2:
                ys2, xs2 = np.nonzero(m)
                out.append({"pix": [[int(a_ + x), int(b_ + y)] for a_, b_ in zip(xs2[::7].tolist(), ys2[::7].tolist())], "side": side, "nodes": snapped, "len": round(L / PX, 2), "w": round(wid / PX, 3),
                            "bbox": [round((x - O) / PX, 2), round((y - O) / PX, 2), round((x + w - O) / PX, 2), round((y + h - O) / PX, 2)]})
                print(side, " ".join(snapped), out[-1]["len"], out[-1]["w"])
        json.dump(out, open(os.path.join(HI, "lanes_%s.json" % side), "w"))


if __name__ == "__main__":
    main()
