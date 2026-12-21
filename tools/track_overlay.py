#!/usr/bin/env python3
"""Draw the KiCad tracks/vias/pads over the stitched photos to spot untraced copper.
usage: track_overlay.py OUTDIR  -> OUTDIR/tov_F.jpg, tov_B.jpg (200 px/mm, origin 220)"""
import os, sys, cv2, numpy as np, pcbnew
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
out = sys.argv[1]
b = pcbnew.LoadBoard(os.path.join(ROOT, "kicad/ledger_nano_splus.kicad_pcb"))
P = lambda v: (int((pcbnew.ToMM(v.x) - 100) * 200 + 220), int((pcbnew.ToMM(v.y) - 100) * 200 + 220))
for side, img, layer in (("F", "stitched_front_bare.jpg", pcbnew.F_Cu), ("B", "stitched_back.jpg", pcbnew.B_Cu)):
    im = cv2.imread(os.path.join(ROOT, "docs/img", img))
    ov = im.copy()
    for t in b.GetTracks():
        if isinstance(t, pcbnew.PCB_VIA):
            cv2.circle(ov, P(t.GetPosition()), 50, (255, 0, 255) if t.GetNetname() else (0, 0, 255), 6)
        elif t.GetLayer() == layer:
            cv2.line(ov, P(t.GetStart()), P(t.GetEnd()), (0, 255, 255), max(4, int(pcbnew.ToMM(t.GetWidth()) * 200)))
    for d in b.GetDrawings():
        if d.GetLayer() == layer and d.GetShape() == pcbnew.SHAPE_T_POLY:
            ps = d.GetPolyShape()
            for k in range(ps.OutlineCount()):
                o = ps.Outline(k)
                pts = np.array([P(o.CPoint(i)) for i in range(o.PointCount())], np.int32)
                cv2.fillPoly(ov, [pts], (0, 200, 255))
    for fp in b.GetFootprints():
        for pd in fp.Pads():
            if pd.GetLayerSet().Contains(layer):
                c = (0, 255, 0) if pd.GetNetname() else (0, 0, 255)
                bb = pd.GetBoundingBox()
                cv2.rectangle(ov, P(bb.GetOrigin()), P(bb.GetEnd()), c, 4)
    cv2.imwrite(os.path.join(out, "tov_%s.jpg" % side), cv2.addWeighted(im, 0.45, ov, 0.55, 0), [cv2.IMWRITE_JPEG_QUALITY, 85])
