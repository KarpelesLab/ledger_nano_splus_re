#!/usr/bin/env python3
"""uncovered.py MOSAIC_DIR [OUTDIR]: find copper lanes visible on the hi-res photo mosaics that no entered track,
island polygon, pad or via covers - i.e. traces still missing from the reconstruction.

Lane pixels = copper (brighter than the local background) that is thin (distance to the copper edge <= 0.12 mm,
so wide ground pours are excluded) and not silkscreen. Everything within 0.12 mm of an entered track, pad, via or
copper polygon is removed; the remaining connected pieces longer than 0.6 mm are listed with their extent and
written as an overlay (red) per side."""
import os, sys, json, re
import numpy as np, cv2, pcbnew

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = sys.argv[1]
OUT = sys.argv[2] if len(sys.argv) > 2 else D
P, O = 300.0, 330
b = pcbnew.LoadBoard(os.path.join(ROOT, "kicad/ledger_nano_splus.kicad_pcb"))
tracks = json.load(open(os.path.join(ROOT, "tools/tracks.json")))
copper = json.load(open(os.path.join(ROOT, "tools/copper.json")))
Q = lambda x, y: (int(round(x * P + O)), int(round(y * P + O)))

for side, f, lay in (("F", "m3_bare.jpg", pcbnew.F_Cu), ("B", "m3_back.jpg", pcbnew.B_Cu)):
    im = cv2.imread(os.path.join(D, f))
    hsv = cv2.cvtColor(im, cv2.COLOR_BGR2HSV)
    v = cv2.GaussianBlur(hsv[..., 2].astype(np.float32), (0, 0), 3)
    bg = cv2.GaussianBlur(v, (0, 0), 42)
    cu = ((v - bg) > 0).astype(np.uint8)
    cu = cv2.morphologyEx(cu, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    silk = ((hsv[..., 1] < 80) & (hsv[..., 2] > 140)) | ((hsv[..., 0] < 30) & (hsv[..., 1] > 80) & (hsv[..., 2] > 120))
    dt = cv2.distanceTransform(cu, cv2.DIST_L2, 5)
    wide = cv2.dilate((dt > 0.12 * P).astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(0.5 * P),) * 2))
    lane = (cu > 0) & (wide == 0) & ~silk
    cov = np.zeros(cu.shape, np.uint8)
    for t in tracks:
        if t["layer"] == side:
            cv2.polylines(cov, [np.array([Q(*p) for p in t["pts"]], np.int32)], False, 1, int((t["w"] + 0.24) * P))
    for poly in copper["polys"] + json.load(open(os.path.join(ROOT, "tools/copper_gnd.json"))):
        if poly["layer"] == side:
            pts = np.array([Q(*p) for p in poly["pts"]], np.int32)
            cv2.fillPoly(cov, [pts], 1); cv2.polylines(cov, [pts], True, 1, int(0.24 * P))
    for fp in b.GetFootprints():
        for pd in fp.Pads():
            if not pd.IsOnLayer(lay):
                continue
            c = Q(pcbnew.ToMM(pd.GetPosition().x) - 100, pcbnew.ToMM(pd.GetPosition().y) - 100)
            sz = pd.GetSize(lay)
            r = int((max(pcbnew.ToMM(sz.x), pcbnew.ToMM(sz.y)) / 2 + 0.15) * P)
            cv2.circle(cov, c, r, 1, -1)
    for tr in b.GetTracks():
        if isinstance(tr, pcbnew.PCB_VIA):
            cv2.circle(cov, Q(pcbnew.ToMM(tr.GetPosition().x) - 100, pcbnew.ToMM(tr.GetPosition().y) - 100), int(0.35 * P), 1, -1)
    # board edge margin
    edge = np.zeros(cu.shape, np.uint8)
    ol = pcbnew.SHAPE_POLY_SET(); b.GetBoardPolygonOutlines(ol, True)
    o = ol.Outline(0)
    cv2.fillPoly(edge, [np.array([Q(pcbnew.ToMM(o.CPoint(i).x) - 100, pcbnew.ToMM(o.CPoint(i).y) - 100) for i in range(o.PointCount())], np.int32)], 1)
    edge = cv2.erode(edge, np.ones((int(0.3 * P),) * 2, np.uint8))
    miss = (lane & (cov == 0) & (edge > 0)).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(miss, 8)
    ov = im.copy(); ov[cu == 0] = (ov[cu == 0] * 0.3).astype(np.uint8)
    found = []
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if max(w, h) < 0.6 * P or a < 0.08 * P * P * 0.3:
            continue
        found.append(((x - O) / P, (y - O) / P, (x + w - O) / P, (y + h - O) / P, a / P / P))
        ov[lab == i] = (0, 0, 255)
    for x0, y0, x1, y1, a in sorted(found):
        print("%s missing lane: x %.2f-%.2f  y %.2f-%.2f  (%.2f mm2)" % (side, x0, x1, y0, y1, a))
    cv2.imwrite(os.path.join(OUT, "uncovered_%s.jpg" % side), cv2.resize(ov, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA))
