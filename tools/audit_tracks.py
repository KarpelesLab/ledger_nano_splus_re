#!/usr/bin/env python3
"""audit_tracks.py MOSAIC_DIR: check every hand-entered track (tools/tracks.json) against the copper visible on the
hi-res photo mosaics (m3_bare.jpg / m3_back.jpg, 300 px/mm, board origin at pixel 330, front view).

Copper under solder mask is brighter than the bare laminate around it, so a pixel is "copper" when its brightness is
above the local background. Silkscreen (bright, unsaturated) and pads/vias are "unknown" and skipped. Each track is
sampled every 0.02 mm along its centre line; a track whose known samples fall off copper over a run longer than
0.12 mm crosses an isolation gap and is listed (worst first) with the board position of the gap."""
import os, sys, json, cv2, numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = sys.argv[1]
P, O = 300.0, 330
out = []
pads = json.load(open(os.path.join(D, "pads.json"))) if os.path.exists(os.path.join(D, "pads.json")) else None


def masks(img):
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    v = cv2.GaussianBlur(hsv[..., 2].astype(np.float32), (0, 0), 3)
    bg = cv2.GaussianBlur(v, (0, 0), 42)
    cu = (v - bg) > 0
    unk = (hsv[..., 1] < 80) & (hsv[..., 2] > 140)              # silk, solder, gold: no information
    unk |= (hsv[..., 0] < 30) & (hsv[..., 1] > 80) & (hsv[..., 2] > 120)   # gold/yellow pads and via rings
    unk = cv2.dilate(unk.astype(np.uint8), np.ones((7, 7), np.uint8)) > 0
    return cu, unk


tracks = json.load(open(os.path.join(ROOT, "tools/tracks.json")))
M = {}
for side, f in (("F", "m3_bare.jpg"), ("B", "m3_back.jpg")):
    M[side] = masks(cv2.imread(os.path.join(D, f)))
res = []
for i, t in enumerate(tracks):
    cu, unk = M[t["layer"]]
    pts = np.array(t["pts"], float)
    run, worst, where, n_known, n_off = 0.0, 0.0, None, 0, 0
    for a, b in zip(pts, pts[1:]):
        L = np.hypot(*(b - a))
        for s in np.arange(0, L, 0.02):
            p = a + (b - a) * s / max(L, 1e-9)
            X, Y = int(round(p[0] * P + O)), int(round(p[1] * P + O))
            if not (0 <= Y < cu.shape[0] and 0 <= X < cu.shape[1]) or unk[Y, X]:
                run = 0.0
                continue
            n_known += 1
            if cu[Y, X]:
                run = 0.0
            else:
                n_off += 1
                run += 0.02
                if run > worst:
                    worst, where = run, (round(p[0], 2), round(p[1], 2))
    res.append((worst, i, t["layer"], t["net"], where, n_off, n_known))
res.sort(reverse=True)
for worst, i, side, net, where, n_off, n_known in res:
    if worst > 0.12:
        print("%-16s %s track %3d: off copper for %.2f mm at %s  (%d/%d samples off)" % (net, side, i, worst, where,
                                                                                      n_off, n_known))
