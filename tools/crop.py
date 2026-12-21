#!/usr/bin/env python3
"""crop.py OUT x0 y0 x1 y1 [F|B|FB] [scale]: annotated crop of the stitched photos (board mm, front view)."""
import os, sys, cv2, numpy as np, pcbnew
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
out = sys.argv[1]; x0, y0, x1, y1 = map(float, sys.argv[2:6]); sides = sys.argv[6] if len(sys.argv) > 6 else "FB"
sc = float(sys.argv[7]) if len(sys.argv) > 7 else 1.0
b = pcbnew.LoadBoard(os.path.join(ROOT, "kicad/ledger_nano_splus.kicad_pcb"))
import re
_src = open(os.path.join(ROOT, "tools/gen_kicad.py")).read()
_blk = _src[_src.index("VIAS = ["):_src.index("NETS = {}")]
VIAS = [tuple(map(float, m)) for m in re.findall(r"\(([\d.]+), ([\d.]+)\)", _blk)]   # same order as route_tracks.py
tiles = []
for side in sides:
    im = cv2.imread(os.path.join(ROOT, "docs/img", "stitched_front_bare.jpg" if side == "F" else "stitched_back.jpg"))
    if os.environ.get("ISLDIR"):        # pre-rendered island overlay (same frame as the photo)
        im = cv2.imread(os.path.join(os.environ["ISLDIR"], "islov_%s.jpg" % side))
    X0, Y0, X1, Y1 = [int(v * 200 + 220) for v in (x0, y0, x1, y1)]
    c = im[Y0:Y1, X0:X1].copy()
    gp = os.environ.get("GAPDIR")
    if gp and os.path.exists(os.path.join(gp, "gap_%s.png" % side)):
        g = cv2.imread(os.path.join(gp, "gap_%s.png" % side), 0)[Y0:Y1, X0:X1] > 0
        c[g] = (c[g] * 0.25 + np.array([255, 0, 255]) * 0.75).astype(np.uint8)
    c = cv2.resize(c, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA)
    P = lambda x, y: (int(((pcbnew.ToMM(x) - 100) * 200 + 220 - X0) * sc), int(((pcbnew.ToMM(y) - 100) * 200 + 220 - Y0) * sc))
    layer = pcbnew.F_Cu if side == "F" else pcbnew.B_Cu
    if os.environ.get("GRID"):          # mm grid: thin lines every 0.5 mm, labels every 1 mm
        import math
        for gx in np.arange(math.ceil(x0 * 2) / 2, x1, 0.5):
            X = int((gx - x0) * 200 * sc)
            cv2.line(c, (X, 0), (X, c.shape[0]), (255, 255, 255) if gx % 1 == 0 else (150, 150, 150), 1)
            if gx % 1 == 0:
                cv2.putText(c, "%g" % gx, (X + 2, 14), 0, 0.45, (255, 255, 255), 1)
        for gy in np.arange(math.ceil(y0 * 2) / 2, y1, 0.5):
            Y = int((gy - y0) * 200 * sc)
            cv2.line(c, (0, Y), (c.shape[1], Y), (255, 255, 255) if gy % 1 == 0 else (150, 150, 150), 1)
            if gy % 1 == 0:
                cv2.putText(c, "%g" % gy, (2, Y - 2), 0, 0.45, (255, 255, 255), 1)
    for fp in b.GetFootprints():
        for pd in fp.Pads():
            if not pd.GetLayerSet().Contains(layer): continue
            x, y = P(pd.GetPosition().x, pd.GetPosition().y)
            if not (0 <= x < c.shape[1] and 0 <= y < c.shape[0]): continue
            t = fp.GetReference() + "." + pd.GetNumber()
            cv2.putText(c, t, (x - 7 * len(t), y + 5), 0, 0.5, (0, 0, 0), 4); cv2.putText(c, t, (x - 7 * len(t), y + 5), 0, 0.5, (0, 255, 255), 1)
    for i, (vx, vy) in enumerate(VIAS):
        x, y = P(pcbnew.FromMM(vx + 100), pcbnew.FromMM(vy + 100))
        if 0 <= x < c.shape[1] and 0 <= y < c.shape[0]:
            cv2.putText(c, "v%d" % i, (x + 10, y - 10), 0, 0.5, (0, 0, 0), 4); cv2.putText(c, "v%d" % i, (x + 10, y - 10), 0, 0.5, (255, 120, 255), 1)
    cv2.putText(c, side, (10, 30), 0, 1, (255, 255, 255), 2)
    tiles.append(c)
cv2.imwrite(out, np.vstack(tiles) if len(tiles) > 1 and tiles[0].shape[1] > tiles[0].shape[0] else np.hstack(tiles))
