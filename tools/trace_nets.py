#!/usr/bin/env python3
"""Trace copper connectivity from the stitched photos.

For each side, copper is segmented from the photo (copper under green mask is
lighter than bare laminate; tinned/gold pads are added from the KiCad pads).
Connected copper islands on the two sides are joined through the vias, and
every pad is assigned to the island it sits on. The largest island is GND
(the pour on both sides).

Writes tools/nets_auto.json  ({net: [[ref, pad], ...]}),
       tools/copper_auto.json (island outlines for non-GND nets + via nets),
       docs/img/trace_{front,back}.jpg (check images, one colour per net).

Needs: KiCad pcbnew (reads kicad/ledger_nano_splus.kicad_pcb for pad/via
geometry), numpy, opencv (python3 -m pip install opencv-python-headless).
Overrides that the photos can't resolve are in tools/net_fixes.json.
"""
import json, os, sys
import numpy as np
import cv2
import pcbnew

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PX, O = 200.0, 220          # stitched images: px = mm*200 + 220
OX = OY = 100.0
board = pcbnew.LoadBoard(os.path.join(ROOT, "kicad/ledger_nano_splus.kicad_pcb"))


def to_px(x, y):
    return int(round((x - OX) * PX + O)), int(round((y - OY) * PX + O))


def copper_mask(img_path, bh_thr=26, scale=1.0):
    if scale != 1.0:
        return copper_mask_ridge(img_path, scale=scale)
    """Copper = lighter-green areas, split by the narrow dark isolation gaps.

    Gaps are found with a black-hat filter on the green channel (narrow dark ridges, < ~0.2 mm),
    bare laminate (wide dark areas) by a local-brightness threshold."""
    im = cv2.imread(img_path)
    hsv = cv2.cvtColor(im, cv2.COLOR_BGR2HSV)
    G = im[..., 1].astype(np.float32)
    bh = cv2.morphologyEx(G, cv2.MORPH_BLACKHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (25, 25)))
    n = (G - cv2.GaussianBlur(G, (0, 0), 40))
    green = (hsv[..., 0] > 35) & (hsv[..., 0] < 90) & (hsv[..., 1] > 60)
    vals = n[green]
    lo, hi = np.percentile(vals, 1), np.percentile(vals, 99)
    t, _ = cv2.threshold(np.clip((vals - lo) / (hi - lo) * 255, 0, 255).astype(np.uint8), 0, 255,
                         cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    thr = lo + t / 255 * (hi - lo)
    # normalise the black-hat by local contrast so blurry / low-contrast photo areas still show gaps
    sd = np.sqrt(np.maximum(cv2.GaussianBlur(G * G, (0, 0), 40) - cv2.GaussianBlur(G, (0, 0), 40) ** 2, 1))
    bh = bh / sd * 12
    gap = (bh > bh_thr).astype(np.uint8)
    gap = cv2.morphologyEx(gap, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    cu = ((n > thr) & green & (gap == 0)).astype(np.uint8)
    cu = cv2.morphologyEx(cu, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    silk = ((hsv[..., 1] < 60) & (hsv[..., 2] > 150)).astype(np.uint8)
    return im, cu, silk


def copper_mask_ridge(img_path, lo=0.15, hi=0.4, scale=1.0):
    """Copper islands = everything that is not an isolation gap.

    Gaps (the dark lines between copper areas, ~0.1 mm) are found two ways: a Sato dark-ridge filter at
    the gap's scale (sigma 4-8 px at 200 px/mm) with hysteresis, and pixels clearly darker than their
    neighbourhood (which also catches bare laminate). Silkscreen and bare metal are never gaps.
    `scale` = image px/mm / 200."""
    from skimage.filters import sato, apply_hysteresis_threshold
    im = cv2.imread(img_path)
    hsv = cv2.cvtColor(im, cv2.COLOR_BGR2HSV)
    G = im[..., 1].astype(np.float32)
    r = sato(G / 255, sigmas=[4 * scale, 6 * scale, 8 * scale], black_ridges=True)
    r /= np.percentile(r, 99.5)
    d = G - cv2.GaussianBlur(G, (0, 0), 25 * scale)
    k = int(round(5 * scale)) | 1
    silk = cv2.dilate(((hsv[..., 1] < 70) & (hsv[..., 2] > 140)).astype(np.uint8), np.ones((k, k), np.uint8))
    metal = ((hsv[..., 1] < 90) & (hsv[..., 2] > 120)) | ((hsv[..., 0] < 34) & (hsv[..., 1] > 80) & (hsv[..., 2] > 110))
    gap = (apply_hysteresis_threshold(r, lo, hi) | (d < -12)) & (silk == 0) & (~metal)
    kd = int(round(3 * scale)) | 1
    gap = cv2.dilate(gap.astype(np.uint8), np.ones((kd, kd), np.uint8))
    cu = cv2.morphologyEx((1 - gap).astype(np.uint8), cv2.MORPH_OPEN, np.ones((k, k), np.uint8))
    return im, cu, silk


def main():
    fixes = json.load(open(os.path.join(ROOT, "tools/net_fixes.json"))) if os.path.exists(
        os.path.join(ROOT, "tools/net_fixes.json")) else {}
    sides = {"F": "docs/img/stitched_front_bare.jpg", "B": "docs/img/stitched_back.jpg"}
    pads = []          # (ref, num, side, poly-mask-drawer)
    for fp in board.GetFootprints():
        for pd in fp.Pads():
            ls = pd.GetLayerSet()
            for side, layer in (("F", pcbnew.F_Cu), ("B", pcbnew.B_Cu)):
                if ls.Contains(layer):
                    poly = pd.GetEffectivePolygon(layer, pcbnew.ERROR_INSIDE)
                    o = poly.Outline(0)
                    pts = np.array([to_px(pcbnew.ToMM(o.CPoint(i).x), pcbnew.ToMM(o.CPoint(i).y))
                                    for i in range(o.PointCount())], np.int32)
                    pads.append((fp.GetReference(), pd.GetNumber(), side, pts, ls.Contains(pcbnew.F_Cu) and ls.Contains(pcbnew.B_Cu)))
    vias = [(pcbnew.ToMM(t.GetPosition().x), pcbnew.ToMM(t.GetPosition().y)) for t in board.GetTracks()
            if isinstance(t, pcbnew.PCB_VIA)]
    edge = np.zeros(1)
    labels, imgs, nlab = {}, {}, {}
    offset = 0
    for side, path in sides.items():
        im, cu, silk = copper_mask(os.path.join(ROOT, path))
        H, W = cu.shape
        # board area only
        bmask = np.zeros_like(cu)
        bb = board.GetBoardEdgesBoundingBox()
        outline = pcbnew.SHAPE_POLY_SET()
        board.GetBoardPolygonOutlines(outline, True)
        for k in range(outline.OutlineCount()):
            o = outline.Outline(k)
            pts = np.array([to_px(pcbnew.ToMM(o.CPoint(i).x), pcbnew.ToMM(o.CPoint(i).y))
                            for i in range(o.PointCount())], np.int32)
            cv2.fillPoly(bmask, [pts], 1)
        bmask = cv2.erode(bmask, np.ones((9, 9), np.uint8))
        cu &= bmask
        # tinned pads are copper (the photo shows them silver/gold, not green)
        for ref, num, s, pts, _ in pads:
            if s == side:
                cv2.fillPoly(cu, [pts], 1)
                cv2.polylines(cu, [pts], True, 1, 25)
        for x, y in vias:
            cv2.circle(cu, to_px(x, y), 50, 1, -1)
        # silk printed on copper (text on the pour): fill silk blobs whose surroundings are
        # almost all copper. Outlines that cross isolation gaps touch dark gap pixels and stay open.
        sil = (silk & bmask).astype(np.uint8)
        sil = cv2.dilate(sil, np.ones((5, 5), np.uint8))
        ns, sl = cv2.connectedComponents(sil, connectivity=8)
        ring = cv2.dilate(sl.astype(np.float32), np.ones((9, 9), np.uint8)).astype(np.int32)
        ring[sl > 0] = 0
        tot = np.bincount(ring.ravel(), minlength=ns)
        cuc = np.bincount(ring.ravel(), weights=cu.ravel().astype(np.float64), minlength=ns)
        ok = (tot > 0) & (cuc / np.maximum(tot, 1) > 0.9)
        ok[0] = False
        cu |= ok[sl].astype(np.uint8)
        # manual cuts / bridges (board mm): {"F": {"cut": [[x0,y0,x1,y1,w]], "bridge": [...]}}
        for x0, y0, x1, y1, w in fixes.get(side, {}).get("cut", []):
            cv2.line(cu, to_px(x0 + OX, y0 + OY), to_px(x1 + OX, y1 + OY), 0, int(w * PX))
        for x0, y0, x1, y1, w in fixes.get(side, {}).get("bridge", []):
            cv2.line(cu, to_px(x0 + OX, y0 + OY), to_px(x1 + OX, y1 + OY), 1, int(w * PX))
        n, lab = cv2.connectedComponents(cu, connectivity=4)
        lab = lab.astype(np.int32)
        lab[lab > 0] += offset
        labels[side], imgs[side] = lab, im
        offset += n
    # union-find over islands
    par = list(range(offset + 1))

    def f(a):
        while par[a] != a:
            par[a] = par[par[a]]
            a = par[a]
        return a

    def u(a, b):
        if a and b:
            par[f(a)] = f(b)

    def lab_at(side, x, y, r=6):
        X, Y = to_px(x, y)
        w = labels[side][Y - r:Y + r + 1, X - r:X + r + 1]
        v = w[w > 0]
        return int(np.bincount(v).argmax()) if v.size else 0

    for x, y in vias:
        u(lab_at("F", x, y), lab_at("B", x, y))
    padlab = {}
    for ref, num, s, pts, through in pads:
        c = pts.mean(0)
        X, Y = int(c[0]), int(c[1])
        w = labels[s][Y - 3:Y + 4, X - 3:X + 4]
        v = w[w > 0]
        l = int(np.bincount(v).argmax()) if v.size else 0
        padlab.setdefault((ref, num), []).append(l)
    for k, ls in padlab.items():
        for a in ls[1:]:
            u(ls[0], a)
    # area per root -> GND = largest
    area = {}
    for side in sides:
        ids, cnt = np.unique(labels[side], return_counts=True)
        for i, c in zip(ids, cnt):
            if i:
                area[f(int(i))] = area.get(f(int(i)), 0) + int(c)
    gnd = max(area, key=area.get)
    groups = {}
    for (ref, num), ls in padlab.items():
        r = f(ls[0]) if ls[0] else None
        groups.setdefault(r, []).append([ref, num])
    nets = {}
    names = fixes.get("names", {})
    single = []
    for r, members in groups.items():
        if r is None:
            continue
        refs = sorted(members)
        if r == gnd:
            nets["GND"] = refs
            continue
        if len(refs) < 2 and not any(m[0].startswith("TP") for m in refs):
            single.append(refs[0])
            continue
        key = "%s.%s" % tuple(refs[0])
        nm = None
        for m in refs:
            if "%s.%s" % tuple(m) in names:
                nm = names["%s.%s" % tuple(m)]
        nets[nm or "N_%s_%s" % tuple(refs[0])] = refs
    # remember root -> net for copper export
    rootnet = {}
    for nm, members in nets.items():
        for m in members:
            ls = padlab[tuple(m)]
            if ls[0]:
                rootnet[f(ls[0])] = nm
    json.dump(dict(sorted(nets.items())), open(os.path.join(ROOT, "tools/nets_auto.json"), "w"), indent=1)
    # copper polygons per non-GND island, and via nets
    polys = []
    for side in sides:
        lab = labels[side]
        roots = np.vectorize(lambda v: f(int(v)) if v else 0, otypes=[np.int64])(np.unique(lab))
        for v in np.unique(lab):
            if not v:
                continue
            r = f(int(v))
            nm = rootnet.get(r)
            if not nm or nm == "GND":
                continue
            m = (lab == v).astype(np.uint8)
            cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            for c in cs:
                if cv2.contourArea(c) < 400:
                    continue
                c = cv2.approxPolyDP(c, 2.5, True)[:, 0, :]
                polys.append({"layer": side, "net": nm,
                              "pts": [[round((x - O) / PX, 3), round((y - O) / PX, 3)] for x, y in c]})
    vn = []
    for x, y in vias:
        r = f(lab_at("F", x, y)) if lab_at("F", x, y) else 0
        vn.append({"xy": [round(x - OX, 3), round(y - OY, 3)], "net": rootnet.get(r) or ("GND" if r == gnd else None)})
    json.dump({"polys": polys, "vias": vn}, open(os.path.join(ROOT, "tools/copper_auto.json"), "w"))
    # check images
    rng = np.random.default_rng(1)
    col = {nm: rng.integers(60, 255, 3).tolist() for nm in nets}
    col["GND"] = [90, 90, 90]
    for side in sides:
        lab = labels[side]
        lut = np.zeros((offset + 1, 3), np.uint8)
        for v in range(1, offset + 1):
            nm = rootnet.get(f(v)) or ("GND" if f(v) == gnd else None)
            if nm:
                lut[v] = col[nm]
        over = lut[lab]
        im = imgs[side].copy()
        m = lab > 0
        im[m] = (im[m] * 0.35 + over[m] * 0.65).astype(np.uint8)
        for nm, members in nets.items():
            if nm == "GND":
                continue
            for ref, num in members:
                for r2, n2, s, pts, _ in pads:
                    if r2 == ref and n2 == num and s == side:
                        c = pts.mean(0).astype(int)
                        cv2.putText(im, nm[:14], (int(c[0]) - 40, int(c[1]) + 8), 0, 0.9, (0, 0, 0), 5)
                        cv2.putText(im, nm[:14], (int(c[0]) - 40, int(c[1]) + 8), 0, 0.9, (255, 255, 255), 2)
        cv2.imwrite(os.path.join(ROOT, "docs/img/trace_%s.jpg" % {"F": "front", "B": "back"}[side]), im,
                    [cv2.IMWRITE_JPEG_QUALITY, 85])
    print("nets:", len(nets), "GND pads:", len(nets.get("GND", [])), "unconnected single pads:", len(single))
    for nm, mem in sorted(nets.items()):
        if nm != "GND":
            print(" ", nm, " ".join("%s.%s" % tuple(m) for m in mem))


if __name__ == "__main__":
    main()
