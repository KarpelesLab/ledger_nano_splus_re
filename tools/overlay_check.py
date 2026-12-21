#!/usr/bin/env python3
"""Draw the KiCad pads/vias/outline over the stitched photos (docs/img/kicad_overlay_*.jpg)."""
import os, sys, subprocess, json
import pcbnew
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
b = pcbnew.LoadBoard(os.path.join(ROOT, "kicad/ledger_nano_splus.kicad_pcb"))
OX = OY = 100.0
items = {"F": [], "B": []}
for fp in b.GetFootprints():
    for pd in fp.Pads():
        bb = pd.GetBoundingBox()
        r = [(pcbnew.ToMM(bb.GetX()) - OX), (pcbnew.ToMM(bb.GetY()) - OY),
             (pcbnew.ToMM(bb.GetRight()) - OX), (pcbnew.ToMM(bb.GetBottom()) - OY)]
        on = pd.GetLayerSet()
        if on.Contains(pcbnew.F_Cu): items["F"].append(("pad", r, fp.GetReference()))
        if on.Contains(pcbnew.B_Cu): items["B"].append(("pad", r, fp.GetReference()))
for t in b.GetTracks():
    if isinstance(t, pcbnew.PCB_VIA):
        x, y = pcbnew.ToMM(t.GetPosition().x) - OX, pcbnew.ToMM(t.GetPosition().y) - OY
        for s in "FB": items[s].append(("via", [x - .25, y - .25, x + .25, y + .25], ""))
out = []
for d in b.GetDrawings():
    if d.GetLayer() == pcbnew.Edge_Cuts:
        out.append([[pcbnew.ToMM(p.x) - OX, pcbnew.ToMM(p.y) - OY] for p in d.GetCorners()] if d.GetShape() == pcbnew.SHAPE_T_POLY else
                   [[pcbnew.ToMM(d.GetStart().x) - OX, pcbnew.ToMM(d.GetStart().y) - OY], [pcbnew.ToMM(d.GetEnd().x) - OX, pcbnew.ToMM(d.GetEnd().y) - OY]])
json.dump({"items": items, "edges": out}, open("/tmp/_ov.json" if len(sys.argv) < 2 else sys.argv[1], "w"))
