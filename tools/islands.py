#!/usr/bin/env python3
"""Copper islands from the photos -> nets and copper polygons, with hand review.

    islands.py list [F|B] [x0 y0 x1 y1]   print every island that touches >= 1 pad/via (draft)
    islands.py build                       apply tools/islands_review.json, write copper/nets

Islands come from trace_nets.copper_mask (isolation gaps cut by a ridge filter). Each island is keyed
by "<side>:<sorted node list>" where nodes are "REF.PAD" or "vN" (vias in gen_kicad.py order).

tools/islands_review.json:
    {"accept": {"F:C1.1 C2.1": "+3V0", ...},   island -> net name (null = take the name from the
                                                hand nets); accepted islands are exported as copper
     "pour":   ["F:...", ...],                  ground pours (net GND, not exported as polygons:
                                                KiCad's GND zone stands in for them)
     "exclude": ["C12.2", "B:v17", ...]}        pads that leak into a pour in the segmentation ("S:x" = only on side S)

Build merges, in order: tools/nets_manual.json, hand traces (tools/traces.json via
traces_to_tracks.py), accepted islands, pours; vias join the two sides. Writes tools/copper.json,
tools/nets.json, tools/via_nets.json. Conflicts (a pad pulled into two named nets) are reported.
"""
import json, os, re, sys
import numpy as np
import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Default: docs/img stitched photos (200 px/mm, origin 220). With HIRES=<dir>, use <dir>/m3_bare.jpg and
# <dir>/m3_back.jpg: 300 px/mm sharpest-pixel mosaics built from the raw close-ups (origin 330).
HIRES = os.environ.get("HIRES")
SCALE = 1.5 if HIRES else 1.0
PX, O = 200.0 * SCALE, 220 * SCALE
REACH = int(os.environ.get("REACH", 17 * SCALE)) | 1
CACHE = os.path.join(ROOT, "tools", ".islands_cache.npz")


def nodes_and_masks():
    import pcbnew, importlib.util
    spec = importlib.util.spec_from_file_location("tn", os.path.join(ROOT, "tools/trace_nets.py"))
    tn = importlib.util.module_from_spec(spec); spec.loader.exec_module(tn)
    b = pcbnew.LoadBoard(os.path.join(ROOT, "kicad/ledger_nano_splus.kicad_pcb"))
    P = lambda v: (int(round((pcbnew.ToMM(v.x) - 100) * PX + O)), int(round((pcbnew.ToMM(v.y) - 100) * PX + O)))
    src = open(os.path.join(ROOT, "tools/gen_kicad.py")).read()
    vias = [tuple(map(float, m)) for m in re.findall(r"\(([\d.]+), ([\d.]+)\)", src[src.index("VIAS = ["):src.index("NETS = {}")])]
    res = {}
    for side, img, layer in (("F", "stitched_front_bare.jpg", pcbnew.F_Cu), ("B", "stitched_back.jpg", pcbnew.B_Cu)):
        nodes = []
        for fp in b.GetFootprints():
            for pd in fp.Pads():
                if pd.GetLayerSet().Contains(layer):
                    o = pd.GetEffectivePolygon(layer, pcbnew.ERROR_INSIDE).Outline(0)
                    nodes.append(("%s.%s" % (fp.GetReference(), pd.GetNumber()),
                                  np.array([P(o.CPoint(i)) for i in range(o.PointCount())], np.int32)))
        for i, (x, y) in enumerate(vias):
            nodes.append(("v%d" % i, cv2.ellipse2Poly((int(x * PX + O), int(y * PX + O)), (int(48 * SCALE), int(48 * SCALE)), 0, 0, 360, 20).astype(np.int32)))
        path = os.path.join(HIRES, "m3_bare.jpg" if side == "F" else "m3_back.jpg") if HIRES else os.path.join(ROOT, "docs/img", img)
        _, cu, _ = tn.copper_mask(path, scale=SCALE)
        nm = np.zeros(cu.shape, np.int32)
        for i, (_, p) in enumerate(nodes):
            cv2.fillPoly(nm, [p], i + 1)
        cu[nm > 0] = 0
        n, lab, st, _ = cv2.connectedComponentsWithStats(cu, connectivity=4)
        nd = cv2.dilate(nm.astype(np.float32), np.ones((REACH, REACH), np.uint8)).astype(np.int32)
        sel = (nd > 0) & (lab > 0)
        touch = {}
        for t, k in set(zip(lab[sel].tolist(), nd[sel].tolist())):
            touch.setdefault(t, set()).add(nodes[k - 1][0])
        islands = {}
        for t, s in touch.items():
            key = "%s:%s" % (side, " ".join(sorted(s)))
            islands.setdefault(key, []).append(t)
        res[side] = (lab, st, islands, [n for n, _ in nodes])
    return res, vias


def cmd_list(args):
    res, _ = nodes_and_masks()
    side = args[0] if args else None
    box = list(map(float, args[1:5])) if len(args) >= 5 else None
    for s, (lab, st, islands, _) in res.items():
        if side and s != side:
            continue
        for key, ts in sorted(islands.items()):
            area = sum(int(st[t, 4]) for t in ts)
            if box:
                x, y = st[ts[0], 0], st[ts[0], 1]
                cx, cy = (x - O) / PX, (y - O) / PX
                if not (box[0] <= cx <= box[2] and box[1] <= cy <= box[3]):
                    continue
            print("%8d  %s" % (area, key))


def clip_polys(polys, clr=0.1):
    """Cut tracks of other nets (plus clearance) out of the island polygons: the segmentation can leak
    an island along a neighbouring lane that is already entered as a hand track."""
    tracks = json.load(open(os.path.join(ROOT, "tools/tracks.json")))
    R = 100.0                                   # px/mm of the clipping raster
    out = []
    for p in polys:
        pts = np.array(p["pts"], np.float64)
        x0, y0 = pts.min(0) - 0.5
        W, H = (pts.max(0) - pts.min(0) + 1.0) * R
        m = np.zeros((int(H) + 1, int(W) + 1), np.uint8)
        cv2.fillPoly(m, [np.round((pts - (x0, y0)) * R).astype(np.int32)], 1)
        before = m.sum()
        for t in tracks:
            if t["layer"] != p["layer"] or t["net"] == p["net"]:
                continue
            tp = np.round((np.array(t["pts"]) - (x0, y0)) * R).astype(np.int32)
            cv2.polylines(m, [tp], False, 0, max(1, int(round((t["w"] + 2 * clr) * R))))
        if m.sum() == before:
            out.append(p)
            continue
        cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for c in cs:
            if cv2.contourArea(c) < 0.01 * R * R:
                continue
            c = cv2.approxPolyDP(c, 0.6, True)[:, 0, :]
            if len(c) >= 3:
                out.append({"layer": p["layer"], "net": p["net"],
                            "pts": [[round(float(px) / R + x0, 3), round(float(py) / R + y0, 3)] for px, py in c]})
    return out


def cmd_build():
    import subprocess
    rv = json.load(open(os.path.join(ROOT, "tools/islands_review.json")))
    res, vias = nodes_and_masks()
    par = {}

    def f(a):
        par.setdefault(a, a)
        while par[a] != a:
            par[a] = par[par[a]]; a = par[a]
        return a

    def u(a, b):
        par[f(a)] = f(b)

    names = {}
    # hand nets (manual + traces) first: they also name the groups
    subprocess.run([sys.executable, os.path.join(ROOT, "tools/traces_to_tracks.py")], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    hand = json.load(open(os.path.join(ROOT, "tools/nets.json")))
    hv = json.load(open(os.path.join(ROOT, "tools/via_nets.json")))
    for net, mem in hand.items():
        ks = ["%s.%s" % tuple(m) for m in mem] + [v for v, n in hv.items() if n == net]
        for k in ks:
            u(k, ks[0]); names[k] = net
    excl = set(rv.get("exclude", []))
    polys, gnd_polys = [], []
    for s, (lab, st, islands, _) in res.items():
        for key, ts in islands.items():
            nodes = [n for n in key.split(":", 1)[1].split() if n not in excl and "%s:%s" % (s, n) not in excl]
            if key in rv.get("pour", []):
                for n in nodes:
                    u(n, "GND")
                for tt in ts:                      # pour outlines, for diagnostics only (tools/copper_gnd.json)
                    x, y, w, h, _ = st[tt]
                    m = (lab[y:y + h, x:x + w] == tt).astype(np.uint8)
                    cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                    for c in cs:
                        if cv2.contourArea(c) >= 200 * SCALE * SCALE:
                            c = cv2.approxPolyDP(c, 1.5, True)[:, 0, :]
                            gnd_polys.append({"layer": s, "pts": [[round(float(px + x - O) / PX, 3), round(float(py + y - O) / PX, 3)] for px, py in c]})
                continue
            if key not in rv.get("accept", {}):
                continue
            if not nodes:
                continue
            f(nodes[0])
            for n in nodes[1:]:
                u(n, nodes[0])
            nm = rv["accept"][key]
            if nm:
                names[nodes[0]] = nm
            for t in ts:
                x, y, w, h, _ = st[t]
                m = (lab[y:y + h, x:x + w] == t).astype(np.uint8)
                cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                for c in cs:
                    if cv2.contourArea(c) < 200 * SCALE * SCALE:
                        continue
                    c = cv2.approxPolyDP(c, 1.5, True)[:, 0, :]
                    if len(c) >= 3:
                        polys.append({"layer": s, "node": nodes[0],
                                      "pts": [[round(float(px + x - O) / PX, 3), round(float(py + y - O) / PX, 3)] for px, py in c]})
    # vias join sides implicitly (same node name on both sides); name the groups
    groups = {}
    for k in list(par):
        groups.setdefault(f(k), []).append(k)
    gname, conflicts = {}, []
    for r, mem in groups.items():
        ns = sorted({names[k] for k in mem if k in names} | ({"GND"} if "GND" in mem else set()))
        if len(ns) > 1:
            conflicts.append((ns, sorted(m for m in mem if m != "GND")[:12]))
        pads = sorted(m for m in mem if "." in m)
        gname[r] = ns[0] if ns else ("N_" + (pads[0] if pads else sorted(mem)[0]).replace(".", "_"))
    nets, via_nets = {}, {}
    for r, mem in groups.items():
        if len([m for m in mem if m != "GND"]) < 2 and gname[r] != "GND":
            continue
        for m in mem:
            if "." in m:
                nets.setdefault(gname[r], []).append(m.split(".", 1))
            elif re.fullmatch(r"v\d+", m):
                via_nets[m] = gname[r]
    for p in polys:
        p["net"] = gname[f(p.pop("node"))]
    polys = clip_polys(polys)
    json.dump({k: sorted(v) for k, v in sorted(nets.items())}, open(os.path.join(ROOT, "tools/nets.json"), "w"), indent=1)
    json.dump(via_nets, open(os.path.join(ROOT, "tools/via_nets.json"), "w"), indent=0)
    json.dump({"polys": [p for p in polys if p["net"] != "GND"], "vias": []}, open(os.path.join(ROOT, "tools/copper.json"), "w"))
    json.dump(gnd_polys + [p for p in polys if p["net"] == "GND"], open(os.path.join(ROOT, "tools/copper_gnd.json"), "w"))
    for ns, mem in conflicts:
        print("CONFLICT", " / ".join(ns), ":", " ".join(mem))
    allpads = {n for s in res.values() for n in s[3] if "." in n}
    have = {"%s.%s" % tuple(m) for v in nets.values() for m in v}
    print(len(nets), "nets,", len(polys), "polygons;", len(allpads - have), "pads without a net")


if __name__ == "__main__":
    {"list": lambda: cmd_list(sys.argv[2:]), "build": cmd_build}[sys.argv[1]]()
