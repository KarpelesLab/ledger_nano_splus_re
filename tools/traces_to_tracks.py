#!/usr/bin/env python3
"""Hand-read traces (tools/traces.json) -> tools/tracks.json + tools/nets.json.

traces.json: list of {"net": NAME, "layer": "F"|"B", "w": mm (optional, 0.15), "pts": [...]} where each
point is [x, y] (board mm, front view, origin top-left), "REF.PAD" (pad centre) or "vN" (via N in
gen_kicad.py VIAS order, as labelled by tools/crop.py). Pads named in a trace join its net; nets from
tools/nets_manual.json are merged in. Read off tools/crop.py crops (GRID=1 adds a mm grid).
"""
import json, os, re, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    import pcbnew
    b = pcbnew.LoadBoard(os.path.join(ROOT, "kicad/ledger_nano_splus.kicad_pcb"))
    pads = {}
    for fp in b.GetFootprints():
        for pd in fp.Pads():
            pads.setdefault("%s.%s" % (fp.GetReference(), pd.GetNumber()),
                            [round(pcbnew.ToMM(pd.GetPosition().x) - 100, 3), round(pcbnew.ToMM(pd.GetPosition().y) - 100, 3)])
    src = open(os.path.join(ROOT, "tools/gen_kicad.py")).read()
    vias = [tuple(map(float, m)) for m in re.findall(r"\(([\d.]+), ([\d.]+)\)", src[src.index("VIAS = ["):src.index("NETS = {}")])]
    traces = json.load(open(os.path.join(ROOT, "tools/traces.json")))
    nets = {k: [list(m) for m in v] for k, v in json.load(open(os.path.join(ROOT, "tools/nets_manual.json"))).items()}
    owner = {"%s.%s" % tuple(m): k for k, v in nets.items() for m in v}
    tracks, vianet, errors = [], {}, []
    for t in traces:
        pts = []
        for p in t["pts"]:
            if isinstance(p, list):
                pts.append(p)
            elif re.fullmatch(r"v\d+", p):
                pts.append(list(vias[int(p[1:])])); vianet[p] = t["net"]
            else:
                if p not in pads:
                    errors.append("unknown pad %s" % p); continue
                pts.append(pads[p])
                if owner.get(p, t["net"]) != t["net"]:
                    errors.append("%s on %s and %s" % (p, owner[p], t["net"]))
                owner[p] = t["net"]
        tracks.append({"layer": t["layer"], "net": t["net"], "w": t.get("w", 0.15), "pts": pts})
    for k in list(nets):
        nets[k] = []
    for p, n in owner.items():
        nets.setdefault(n, []).append(p.split(".", 1))
    nets = {k: sorted(v) for k, v in sorted(nets.items()) if v}
    json.dump(tracks, open(os.path.join(ROOT, "tools/tracks.json"), "w"))
    json.dump(nets, open(os.path.join(ROOT, "tools/nets.json"), "w"), indent=1)
    json.dump(vianet, open(os.path.join(ROOT, "tools/via_nets.json"), "w"), indent=0)
    for e in errors:
        print("ERROR", e)
    print(len(tracks), "tracks,", len(nets), "nets,", len(vianet), "vias with nets")


if __name__ == "__main__":
    main()
