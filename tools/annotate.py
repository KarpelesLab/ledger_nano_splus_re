#!/usr/bin/env python3
"""Annotated tiles of the stitched photos with KiCad pad numbers and via indices (for hand tracing).
usage: annotate.py OUTDIR [tile_w_mm tile_h_mm]"""
import os, sys, cv2, numpy as np, pcbnew
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
out = sys.argv[1]; tw = float(sys.argv[2]) if len(sys.argv) > 2 else 9.2; th = float(sys.argv[3]) if len(sys.argv) > 3 else 7.6
b = pcbnew.LoadBoard(os.path.join(ROOT, "kicad/ledger_nano_splus.kicad_pcb"))
P = lambda x, y: (int((pcbnew.ToMM(x) - 100) * 200 + 220), int((pcbnew.ToMM(y) - 100) * 200 + 220))
vias = [t for t in b.GetTracks() if isinstance(t, pcbnew.PCB_VIA)]
for side, img, layer in (("F", "stitched_front_bare", pcbnew.F_Cu), ("B", "stitched_back", pcbnew.B_Cu)):
    im = cv2.imread(os.path.join(ROOT, "docs/img", img + ".jpg"))
    for fp in b.GetFootprints():
        if fp.GetLayer() == (pcbnew.F_Cu if side == "F" else pcbnew.B_Cu) or any(p.GetLayerSet().Contains(layer) for p in fp.Pads()):
            for pd in fp.Pads():
                if not pd.GetLayerSet().Contains(layer): continue
                x, y = P(pd.GetPosition().x, pd.GetPosition().y)
                big = fp.GetReference().startswith(("TP", "R", "C", "D", "Q", "L", "SW", "H")) or pd.GetNumber() in ("1",)
                t = (fp.GetReference() + "." + pd.GetNumber()) if big else pd.GetNumber()
                s = 0.55 if len(t) < 4 else 0.5
                cv2.putText(im, t, (x - 6 * len(t), y + 5), 0, s, (0, 0, 0), 4)
                cv2.putText(im, t, (x - 6 * len(t), y + 5), 0, s, (0, 255, 255), 1)
    for i, v in enumerate(vias):
        x, y = P(v.GetPosition().x, v.GetPosition().y)
        cv2.putText(im, "v%d" % i, (x + 14, y - 14), 0, 0.55, (0, 0, 0), 4)
        cv2.putText(im, "v%d" % i, (x + 14, y - 14), 0, 0.55, (255, 120, 255), 1)
    k = 0
    for y0 in np.arange(0, 14.3, th - 0.6):
        for x0 in np.arange(0, 44.8, tw - 0.8):
            X0, Y0 = int(x0 * 200), int(y0 * 200)
            c = im[Y0:Y0 + int(th * 200) + 440, X0:X0 + int(tw * 200) + 440]
            cv2.imwrite(os.path.join(out, "%s_%d_%d.jpg" % (side, int(y0 / (th - 0.6)), int(x0 / (tw - 0.8)))), c,
                        [cv2.IMWRITE_JPEG_QUALITY, 88])
