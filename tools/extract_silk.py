#!/usr/bin/env python3
"""Silkscreen from the photos -> tools/silk.json (polygons with holes, per side).

White/cream ink is low-saturation and bright. Pads and vias (also bright, bare metal) are masked out
using the KiCad pad/via geometry, as is the USB-C shell on the front. What is left is every printed
label exactly as on the board: reference designators, TP numbers, date/UL codes, pin-1 dots, outlines.
gen_kicad.py puts these on F.SilkS / B.SilkS.
"""
import json, os, re
import numpy as np
import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PX, O = 200.0, 220


def main():
    import pcbnew
    b = pcbnew.LoadBoard(os.path.join(ROOT, "kicad/ledger_nano_splus.kicad_pcb"))
    P = lambda v: (int(round((pcbnew.ToMM(v.x) - 100) * PX + O)), int(round((pcbnew.ToMM(v.y) - 100) * PX + O)))
    src = open(os.path.join(ROOT, "tools/gen_kicad.py")).read()
    vias = [tuple(map(float, m)) for m in re.findall(r"\(([\d.]+), ([\d.]+)\)", src[src.index("VIAS = ["):src.index("NETS = {}")])]
    outline = pcbnew.SHAPE_POLY_SET(); b.GetBoardPolygonOutlines(outline, True)
    out = []
    for side, img, layer in (("F", "stitched_front.jpg", pcbnew.F_Cu), ("B", "stitched_back.jpg", pcbnew.B_Cu)):
        im = cv2.imread(os.path.join(ROOT, "docs/img", img))
        hsv = cv2.cvtColor(im, cv2.COLOR_BGR2HSV)
        silk = ((hsv[..., 1] < 75) & (hsv[..., 2] > 145)).astype(np.uint8)
        keep = np.zeros(silk.shape, np.uint8)
        for k in range(outline.OutlineCount()):
            o = outline.Outline(k)
            cv2.fillPoly(keep, [np.array([P(o.CPoint(i)) for i in range(o.PointCount())], np.int32)], 1)
        keep = cv2.erode(keep, np.ones((21, 21), np.uint8))
        for fp in b.GetFootprints():
            # populated front photo: mask whole component bodies; back photo: pads only
            if side == "F" and not fp.GetReference().startswith(("TP", "H", "FID")) and not fp.IsFlipped():
                bb = fp.GetBoundingBox(False)
                cv2.rectangle(keep, P(bb.GetOrigin()), P(bb.GetEnd()), 0, -1)
            for pd in fp.Pads():
                if pd.GetLayerSet().Contains(layer):
                    o = pd.GetEffectivePolygon(layer, pcbnew.ERROR_INSIDE).Outline(0)
                    pts = np.array([P(o.CPoint(i)) for i in range(o.PointCount())], np.int32)
                    cv2.fillPoly(keep, [pts], 0); cv2.polylines(keep, [pts], True, 0, 30)
        for x, y in vias:
            cv2.circle(keep, (int(x * PX + O), int(y * PX + O)), 70, 0, -1)
        silk &= keep
        silk = cv2.morphologyEx(silk, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
        silk = cv2.morphologyEx(silk, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        n, lab, st, _ = cv2.connectedComponentsWithStats(silk, connectivity=8)
        for i in range(1, n):
            if st[i, cv2.CC_STAT_AREA] < 180:
                silk[lab == i] = 0
        cs, hier = cv2.findContours(silk, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
        if hier is None:
            continue
        hier = hier[0]
        for i, c in enumerate(cs):
            if hier[i][3] != -1 or cv2.contourArea(c) < 150:
                continue
            ring = lambda c: [[round(float(x - O) / PX, 3), round(float(y - O) / PX, 3)]
                              for x, y in cv2.approxPolyDP(c, 1.2, True)[:, 0, :]]
            holes = []
            j = hier[i][2]
            while j != -1:
                if cv2.contourArea(cs[j]) > 30:
                    holes.append(ring(cs[j]))
                j = hier[j][0]
            r = ring(c)
            if len(r) >= 3:
                out.append({"layer": side, "outline": r, "holes": [h for h in holes if len(h) >= 3]})
        dbg = im.copy()
        dbg[silk > 0] = (255, 0, 255)
        cv2.imwrite(os.path.join(ROOT, "docs/img/silk_%s.jpg" % ("front" if side == "F" else "back")),
                    cv2.resize(dbg, None, fx=0.3, fy=0.3), [cv2.IMWRITE_JPEG_QUALITY, 80])
    json.dump(out, open(os.path.join(ROOT, "tools/silk.json"), "w"))
    print(len(out), "silk polygons")


if __name__ == "__main__":
    main()
