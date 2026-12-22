#!/usr/bin/env python3
"""audit_view.py MOSAIC_DIR OUT side x0 y0 x1 y1 [scale]: binarized hi-res mosaic (copper bright, laminate dark) with
the entered tracks (cyan, numbered as in tools/tracks.json) and vias, for checking traces against the photo."""
import os, sys, json, cv2, numpy as np, re
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D, out, side = sys.argv[1], sys.argv[2], sys.argv[3]
x0, y0, x1, y1 = map(float, sys.argv[4:8]); sc = float(sys.argv[8]) if len(sys.argv) > 8 else 1.0
P, O = 300.0, 330
im = cv2.imread(os.path.join(D, "m3_bare.jpg" if side == "F" else "m3_back.jpg"))
x0, y0 = max(x0, -1.0), max(y0, -1.0)
c = im[int(y0 * P + O):int(y1 * P + O), int(x0 * P + O):int(x1 * P + O)]
hsv = cv2.cvtColor(c, cv2.COLOR_BGR2HSV); v = cv2.GaussianBlur(hsv[..., 2].astype(np.float32), (0, 0), 3)
bg = cv2.GaussianBlur(v, (0, 0), 42); m = (v - bg) > 0
o = c.copy(); o[~m] = (o[~m] * 0.25).astype(np.uint8)
o = cv2.resize(o, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA)
Q = lambda x, y: (int(((x - x0) * P) * sc), int(((y - y0) * P) * sc))
for i, t in enumerate(json.load(open(os.path.join(ROOT, "tools/tracks.json")))):
    if t["layer"] != side: continue
    pts = np.array([Q(*p) for p in t["pts"]], np.int32)
    cv2.polylines(o, [pts], False, (255, 255, 0), 1)
    mid = pts[len(pts) // 2]
    if x0 <= t["pts"][len(pts) // 2][0] <= x1 and y0 <= t["pts"][len(pts) // 2][1] <= y1:
        cv2.putText(o, "%d %s" % (i, t["net"][:8]), (int(mid[0]) + 3, int(mid[1]) - 3), 0, 0.4, (0, 255, 255), 1)
src = open(os.path.join(ROOT, "tools/gen_kicad.py")).read()
V = [tuple(map(float, q)) for q in re.findall(r"\(([\d.]+), ([\d.]+)\)", src[src.index("VIAS = ["):src.index("NETS = {}")])]
for k, (x, y) in enumerate(V):
    if x0 <= x <= x1 and y0 <= y <= y1:
        cv2.putText(o, "v%d" % k, Q(x + 0.12, y - 0.05), 0, 0.4, (255, 120, 255), 1)
for g in np.arange(np.ceil(x0), x1, 1.0):
    cv2.putText(o, "%g" % g, (Q(g, y0)[0] + 2, 14), 0, 0.45, (255, 255, 255), 1); cv2.line(o, Q(g, y0), (Q(g, y0)[0], 18), (255, 255, 255), 1)
for g in np.arange(np.ceil(y0), y1, 1.0):
    cv2.putText(o, "%g" % g, (2, Q(x0, g)[1] - 2), 0, 0.45, (255, 255, 255), 1); cv2.line(o, Q(x0, g), (18, Q(x0, g)[1]), (255, 255, 255), 1)
cv2.imwrite(out, o)
