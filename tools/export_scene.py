#!/usr/bin/env python3
"""Export the Nano S+ KiCad reconstruction as kicad/scene.js for kicad/viewer3d.html.

The scene holds the board outline, copper (tracks, vias, pads, GND pours), silkscreen, the photos of
both sides cropped to the board, a mesh for every part (exported from its KiCad 3D model with
kicad-cli as coloured PLY), and the details shown on hover: what each part is, the name of every pin
and what each net does.

Coordinates are millimetres with x right and y up as in KiCad's top view (board corner at 0, 0), and
z up out of the front side, with the board centred on its middle plane.

Usage: python3 tools/export_scene.py   (needs KiCad 10: its pcbnew module and kicad-cli)
"""
import base64
import json
import os
import re
import struct
import subprocess
import sys
import tempfile

import pcbnew

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PCB = os.path.join(ROOT, "kicad", "ledger_nano_splus.kicad_pcb")
OUT = os.path.join(ROOT, "kicad", "scene.js")
OX, OY = 100.0, 100.0          # KiCad position of the board's top-left corner (see gen_kicad.py)
KILIB = "/usr/share/kicad/symbols"

# What each part is (docs/kicad.md, docs/secure_element.md). Markings are drawn on top of the body.
PARTS = {
    "U1": dict(title="ST33K1M5 secure element", package="WLCSP-24 (4 x 6 balls, 0.4 mm), ~1.8 x 2.6 mm",
               notes="STMicroelectronics ST33K1M5 (maskset K460, die marked K460A): dual Cortex-M35P in lockstep, "
                     "up to 1.5 MB flash, EAL6+ platform. Runs Ledger's OS. B1 = VCC (measured); 12 GND balls joined "
                     "on the chip; C1 not GND (fed through R7); MCU link (same as the Nano S, USART1 smartcard mode): A4 = I/O (PA9, R1 pull-up, TP7), D5 = CLK (PA8, TP6), C4 = RST (PA10, TP8, R3 pull-down; middle layer, owner continuity). D3 = display MOSI (not on the MCU). Same chip on the "
                     "Nano S+, Nano Gen5, Flex and Stax.",
               marking="!L!\nKC7A6\n102", mark_box=[1.5, 1.2, 180]),
    "U2": dict(title="STM32F042K6", package="UFQFPN32, 5 x 5 mm",
               notes="Main (non-secure) MCU, as on the Nano S: USB, display, buttons. Marked F042K6 / 6Q23N 1693 / "
                     "CHN 821 A. BOOT0 (pin 31) is tied to the exposed pad (GND).",
               marking="F042K6\n6Q23N 1693\nCHN 821 A", mark_box=[3.9, 2.4, -90]),
    "U3": dict(title="LT3461 boost converter (marked LTAEB): 1 SW, 2 GND, 3 FB, 4 SHDN, 5 VOUT, 6 VIN; display panel VCC", package="SOT-23-6",
               notes="Analog Devices LT3461ES6 step-up converter (marking LTAEB). VIN/SHDN = VBUS, SW -> L1, "
                     "VOUT (C12/C13/D6 cathode) = display panel VCC via R8 -> J1 pin 12; FB from the R8/R10 divider.",
               marking="LTAEB", mark_box=[2.4, 0.8, 180]),
    "U4": dict(title="STUSB4500L USB-C sink controller", package="QFN-24, 4 x 4 mm",
               notes="USB Type-C / Power Delivery sink controller (identified from the 4500L marking, ST logo). "
                     "Handles the CC lines of the USB-C receptacle.",
               marking="4500L", mark_box=[2.6, 1.0, 180]),
    "U5": dict(title="3.0 V LDO (marked AD30)", package="SOT-23-5",
               notes="Same marking as the Nano S 3.0 V LDO. Pinout not traced yet.",
               marking="AD30", mark_box=[2.2, 0.9, 90]),
    "Q1": dict(title="Transistor", package="SOT-23", notes="Next to U4, R12 and C18. Type and role not known yet."),
    "L1": dict(title="Power inductor", package="about 4.4 x 4.4 mm, shielded",
               notes="Inductor of the U3 regulator (from U3 pin 1). Marked N.", marking="N", mark_box=[1.2, 1.2, 0]),
    "J1": dict(title="Display connector, Hirose BM20B(0.8)-16DS-0.4V(51)", package="16-contact board-to-board receptacle, 0.4 mm pitch (back side)",
               notes="Same connector and display pinout as the Nano X (ledger_nano_x_pads/DISPLAY.md): SPI (MOSI, SCLK, CS#, D/C#) "
                     "from the secure element, RES#, VDD, panel VCC, VCOMH/IREF. Pin names taken from the Nano X; pin 2 in the GND pour and "
                     "pin 1 running toward the SE agree with it."),
    "J2": dict(title="USB-C receptacle (Hirose)", package="mid-mount in a 9 mm board slot",
               notes="Marked HRS / H1C22A. 20 SMT contacts on the front, 6 plated pins on the back, 4 shell legs. "
                     "Pad numbers are positional; the USB-C contact mapping is not traced yet."),
    "SW1": dict(title="Left button", package="side-actuated tactile switch", notes="Not traced yet."),
    "SW2": dict(title="Right button", package="side-actuated tactile switch",
                notes="Pads 1/3 go to test pad TP2 through a via; pads 2/4 to ground."),
    "D6": dict(title="Diode", package="SOD-123", notes="With U3 (pin 5) and C12: rectifier or catch diode?"),
    "C2": dict(title="Capacitor", package="0402", notes="Secure element VCC decoupling (U1 ball B1)."),
    "C3": dict(title="Capacitor", package="0402", notes="On the MCU NRST pin."),
    "C5": dict(title="Capacitor", package="0402", notes="MCU VDDIO2 decoupling (pin 17)."),
    "C7": dict(title="Capacitor", package="0402", notes="MCU VDD decoupling (pin 1)."),
    "R1": dict(title="Resistor", package="0402", notes="Pull-up on the SE I/O line (ball A4)."),
    "R4": dict(title="Resistor", package="0402", notes="Pull-up on SE ball A3."),
    "R3": dict(title="Resistor", package="0402", notes="Pull-down on the SE reset line from MCU PA10 (R3.2 at via v48, neck to v38/TP8); R3.1 = GND."),
    "R7": dict(title="Resistor", package="0402", notes="Feeds SE ball C1 (VCC2 or a pulled-up GPIO)."),
}
for i in range(1, 6):
    PARTS.setdefault("D%d" % i, dict(title="Diode (marked P)", package="SOD-523",
                                     notes="Next to the USB-C receptacle: probably ESD protection."))
TESTPADS = {"TP21": "CC2 (via v96)", "TP29": "USB D+ (PA12)", "TP30": "USB D- (PA11), to USB-C back pin B4", "TP20": "CC1 (STUSB4500 pins 1/2, via v95)", "TP18": "+3V0 (SWD supply)", "TP24": "SWCLK", "TP25": "SWDIO", "TP26": "GND", "TP16": "VBUS (LDO EN/input)", "TP2": "Right button SW2 (via next to SW2)", "TP12": "Secure element ball D2 (via in the pad)",
            "TP28": "MCU NRST (pin 4), on C3 (confirmed by the owner)",
            "TP11": "Display D/C# (J1.5), via v24 to an inner layer", "TP22": "Display VCOMH (J1.9, C14)",
            "TP14": "Display MOSI (J1.1)", "TP10": "Display CS# (SE ball C1, owner continuity)", "TP8": "SE reset (MCU PA10 -> SE ball C4, owner continuity; v38, R3 pull-down)", "TP9": "Display panel VCC (C13, via v7)"}

# SE ball names (top view, A1 = silk-dot corner), from docs/secure_element.md
SE = {b: "GND" for b in ("A1", "A2", "A5", "A6", "B2", "B3", "B4", "B5", "B6", "C6", "D6", "D1")}
SE.update({"B1": "VCC (VCC1)", "C1": "not GND (VCC2?)"})
SE["C5"] = "C5: left button (continuity to TP1, measured)"
SE["C2"] = "C2: display D/C# (continuity to TP11, measured)"
SE["C3"] = "C3 (not wired)"
SE["C4"] = "C4: reset from MCU PA10 (continuity to TP8, measured)"
for b in ("A3", "A4", "D2", "D3", "D4", "D5"):
    SE[b] = b + " (signal)"
PIN_NAMES = {"U3": {"1": "SW", "2": "GND", "3": "FB", "4": "SHDN", "5": "VOUT", "6": "VIN"}, "U1": SE, "J1": {"1": "MOSI (SDIN)", "2": "GND", "3": "VDD 3.3 V", "4": "SCLK", "5": "D/C#", "6": "RES#",
              "7": "GND", "8": "CS#", "9": "VCOMH", "10": "IREF", "11": "VDD 3.3 V", "12": "VCC (panel, high voltage)",
              "13": "NC", "14": "NC", "15": "NC", "16": "NC", "MP": "hold-down (GND)"}}
LIB_SYMBOLS = {"U2": ("MCU_ST_STM32F0.kicad_sym", "STM32F042K_4-6_Ux"),
               "U4": ("Interface_USB.kicad_sym", "STUSB4500QTR")}

NETS = {
    "GND": "Ground: the pours on both sides, the MCU exposed pad and BOOT0, the 12 SE ground balls.",
    "SE_VCC": "Secure element supply: U1 ball B1 (measured VCC) up through via v26 to decoupling C2 (confirmed by the owner).",
    "SE_A3": "Secure element ball A3 to series resistor R4, toward the MCU.",
    "SE_IO": "ISO 7816 I/O: SE ball A4 -> R1.1 (R1 = pull-up) -> v114/TP7 -> back -> v67 -> MCU PA9 (USART1_TX, U2 pin 19).",
    "SE_CLK": "SE clock: MCU PA8 (USART1_CK, U2 pin 18) -> v66 -> back -> TP6/v115 -> front along the bottom edge -> SE ball D5 (checked on the pre-rework close-up).",
    "SE_D4": "Display SCLK: J1 pin 4 -> v9 -> front -> v19 -> v22 -> SE ball D4; test pad TP13.",
    "SE_C1": "Display CS#: J1 pin 8 -> v11 -> R7 (pull-up) -> SE ball C1.",
    "SE_D2": "Display RES#: J1 pin 6 -> v10 -> R16 (pull-up) -> v16 -> TP12 -> SE ball D2.",
    "NRST": "MCU reset (pin 4) with C3, to back test pad TP28 through via v46 (confirmed by the owner).",
    "SE_D2": "Display RES#: J1 pin 6 -> v10 -> R16 (pull-up) -> v16 -> TP12 -> SE ball D2.",
    "U4_SDA": "STUSB4500 SDA (pin 8) to back test pad TP5 via v88 (front path partly hidden: to confirm).",
    "U4_SCL": "STUSB4500 SCL (pin 7) to back test pad TP4 via v91 (front path partly hidden: to confirm).",
    "U4_DISCH": "STUSB4500 DISCH (pin 9) to the discharge resistor R13.",
    "U4_VBUS_EN_SNK": "STUSB4500 VBUS_EN_SNK (pin 16) to back test pad TP19 via v80.",
    "USB_DP": "USB D+: MCU PA12 -> v70 -> back -> TP29 -> v103 -> USB-C pad 11, and TP29 -> USB-C back pin B3.",
    "USB_DM": "USB D-: MCU PA11 -> v71 -> back -> TP30 -> back lane under v105 -> USB-C back pin B4.",
    "J2_8_13": "USB-C front pads 8 and 13, tied by the back lane v104 -> v105; not joined to D- on the outer layers (role unknown).",
    "J2_10": "USB-C front pad 10 with ESD diode D2 only.",
    "CC1": "USB-C CC1: STUSB4500 pins 1/2 -> v95 -> back -> TP20 -> v101 -> front -> ESD diode D5 -> USB-C pad 17.",
    "CC2": "USB-C CC2: STUSB4500 pins 4/5 -> v96 -> ESD diode D4 and back test pad TP21 -> diagonal back lane -> USB-C back pin B2.",
    "VBUS_IN": "USB-C VBUS at the connector: back pin B6 -> v102 -> TVS D1, C17, TP15 (v97) -> back lane -> v75 -> R15 (STUSB4500 VBUS_VS_DISCH sense) and Q1 source (pin 2), R12 (gate pull-up).",
    "Q1_GATE": "Gate of the PMOS VBUS switch Q1 (pin 1): R12 to VBUS_IN (off by default), R14 to STUSB4500 VBUS_EN_SNK (pulls the gate low once a contract is in place); front v72 -> back -> v76 -> R14.1.",
    "VBUS": "VBUS as used on the board: LDO U5 (VIN/EN, TP16), boost U3 VIN/L1.2/C10/D6, STUSB4500 DISCH (R13) and VBUS_VS_DISCH (R15). Fed from VBUS_IN through the PMOS switch Q1: drain (pin 3) -> lane under the R15/R14 silk -> C20.2 (LDO input cap) -> U5.1.",
    "VCC_PANEL": "Display panel supply: U3 boost output (pin 5, D6 cathode, C12) and R8.1 (top of the feedback divider) -> v3 -> J1 pin 12 (VCC on the Nano X pinout). Pin 5 / C12 / C13 -> v7 -> TP9 -> back lane -> v3 -> R8.1 and J1 pin 12.",
    "DISP_VDD": "Display logic VDD: J1 pins 3 and 11 tied by a back lane on the inner side of the connector; C16 decoupling; inferred via-in-pad v120 to R16.1 (RES# pull-up) and the inner supply.",
    "DISP_DC": "Display D/C#: J1 pin 5 -> back lane along y=3.85 -> TP11 -> v24 -> SE ball C2 (owner continuity measurement).",
    "DISP_VCOMH": "Display VCOMH: J1 pin 9 -> C14 top pad (VCOMH capacitor, other pad to the ground pour) -> test pad TP22.",
    "DISP_MOSI": "Display MOSI = SE ball D3 only: D3 -> v20 -> back lane (y=11.33) -> around v38 -> v37 -> v32 -> TP14 -> J1 pin 1. No MCU pin on it.",
    "SE_RST": "SE reset, driven by MCU PA10 (pin 20, owner): PA10 -> v65 -> back -> v48 -> R3.2 (R3 pull-down) -> front neck -> v38 -> TP8. Then v38 -> middle layer -> microvia in SE ball C4 (owner continuity TP8-C4; In1 route schematic).",
    "SWDIO": "SWD data: MCU PA13 -> v64 -> back -> v68 -> v117 -> test pad TP25.",
    "SWCLK": "SWD clock: MCU PA14 -> v62 -> back -> test pad TP24 (medium).",
    "BTN_LEFT": "Left button SW1 -> v89 -> back lane along the top edge -> TP1 (R2 pull-up via v59) -> v119 ... SE ball C5 (owner continuity measurement).",
    "BTN_RIGHT": "Right button SW2 -> v34 -> TP2 -> back -> v33 -> R4 (pull-up to +3V0) -> SE ball A3: the SE reads the button directly.",
    "SW2_SIG": "Right button SW2 to test pad TP2 (MCU side not traced yet).",
    "U3_SW": "Boost switch node: U3 pin 1 -> L1.1 (and TP3, v23, v28) -> back lane under the TP22/TP11/TP13 labels -> v15 -> D6 anode (D6 cathode = panel VCC).", 
    "U3_P3": "U3 pin 3 with R10.", "R11_P2": "R11 to back test pad TP23.",
}


mm = pcbnew.ToMM
NC = json.load(open(os.path.join(ROOT, "tools", "no_connect.json")))


def P(v):
    return [round(mm(v.x) - OX, 3), round(OY - mm(v.y), 3)]


def ring(chain):
    return [P(chain.CPoint(i)) for i in range(chain.PointCount())]


def lib_pins(fname, sym):
    t = open(os.path.join(KILIB, fname)).read()
    i = t.index('(symbol "%s"' % sym)
    j = t.find('\n\t(symbol "', i + 10)
    return {n: name for name, n in re.findall(r'\(name "([^"]*)".*?\(number "([^"]*)"', t[i:j], re.S)}


def ply_mesh(ref, tmp):
    """The part's 3D model as coloured triangles, without the board (kicad-cli needs the board in the export)."""
    out = os.path.join(tmp, ref + ".ply")
    r = subprocess.run(["kicad-cli", "pcb", "export", "ply", "-f", "--subst-models", "--component-filter", ref,
                        "-o", out, PCB], capture_output=True, text=True)
    if r.returncode or not os.path.exists(out):
        return None
    lines = open(out).read().split("\n")
    h = lines.index("end_header")
    nv = int(next(l for l in lines if l.startswith("element vertex")).split()[2])
    nf = int(next(l for l in lines if l.startswith("element face")).split()[2])
    verts = [l.split() for l in lines[h + 1:h + 1 + nv]]
    board = {i for i, v in enumerate(verts) if v[6:9] == ["1", "47", "129"]}
    groups = {}          # colour -> list of triangles (vertex positions)
    for l in lines[h + 1 + nv:h + 1 + nv + nf]:
        f = [int(x) for x in l.split()]
        idx = f[1:1 + f[0]]
        if any(i in board for i in idx):
            continue
        col = "#%02x%02x%02x" % tuple(int(c) for c in verts[idx[0]][6:9])
        tri = groups.setdefault(col, [])
        for k in range(1, len(idx) - 1):
            for i in (idx[0], idx[k], idx[k + 1]):
                x, y, z = (float(c) for c in verts[i][:3])
                tri.append((x - OX, y + OY, z - 0.4))
    if not groups:
        return None
    allp = [p for t in groups.values() for p in t]
    lo = [min(p[k] for p in allp) for k in range(3)]
    hi = [max(p[k] for p in allp) for k in range(3)]
    meshes = []
    for col, tri in groups.items():
        # positions quantised to 16 bits over the part's bounding box
        q = []
        for p in tri:
            for k in range(3):
                span = hi[k] - lo[k] or 1
                q.append(round((p[k] - lo[k]) / span * 65535))
        meshes.append({"color": col, "v": base64.b64encode(struct.pack("<%dH" % len(q), *q)).decode()})
    return {"lo": [round(v, 4) for v in lo], "hi": [round(v, 4) for v in hi], "meshes": meshes}


def photos(tmp):
    """The photo underlays embedded in the board (1 mm margin around it, 60 px/mm), cropped to the board."""
    txt = open(PCB).read()
    out = {}
    for layer, key in (("User.3", "front"), ("User.2", "back")):
        m = re.search(r'\(image \(at [^)]*\) \(layer "%s"\)[^\n]*\n\t\t\(data\n(.*?)\n\t\t\)' % re.escape(layer), txt, re.S)
        if not m:
            continue
        raw = os.path.join(tmp, key + "_raw.jpg")
        open(raw, "wb").write(base64.b64decode("".join(re.findall(r'"([^"]*)"', m.group(1)))))
        dst = os.path.join(ROOT, "kicad", "photo_%s.jpg" % key)
        # drop the 1 mm margin; the back photo is already flopped to the front view, as KiCad shows it
        subprocess.check_call(["magick", raw, "-shave", "60x60", "-quality", "85", dst])
        out[key] = os.path.basename(dst)
    return out


def main():
    board = pcbnew.LoadBoard(PCB)
    thick = mm(board.GetDesignSettings().GetBoardThickness())
    tmp = tempfile.mkdtemp()

    outline = pcbnew.SHAPE_POLY_SET()
    board.GetBoardPolygonOutlines(outline, True)
    scene = {"thickness": thick, "outline": ring(outline.Outline(0)), "tracks": [], "vias": [], "pads": [],
             "fills": [], "silk": [], "parts": [], "nets": NETS, "photos": photos(tmp)}

    for t in board.GetTracks():
        if t.GetClass() == "PCB_VIA":
            scene["vias"].append({"at": P(t.GetPosition()), "d": round(mm(t.GetWidth(pcbnew.F_Cu)), 3),
                                  "net": t.GetNetname()})
        else:
            scene["tracks"].append({"a": P(t.GetStart()), "b": P(t.GetEnd()), "w": round(mm(t.GetWidth()), 3),
                                    "side": {pcbnew.F_Cu: "front", pcbnew.B_Cu: "back"}.get(t.GetLayer(), "inner"), "net": t.GetNetname()})

    for z in board.Zones():
        for layer, side in ((pcbnew.F_Cu, "front"), (pcbnew.B_Cu, "back")):
            if not z.IsOnLayer(layer):
                continue
            # KiCad stores fills fractured (holes joined to the outline by zero-width slits); triangulating that
            # leaves hairline cracks in the viewer, so export real outlines + holes
            polys = pcbnew.SHAPE_POLY_SET(z.GetFilledPolysList(layer))
            polys.Unfracture()
            for i in range(polys.OutlineCount()):
                rings = [ring(polys.Outline(i))] + [ring(polys.Hole(i, j)) for j in range(polys.HoleCount(i))]
                scene["fills"].append({"side": side, "net": z.GetNetname(), "rings": rings})

    # silkscreen as filled polygons
    for layer, side in ((pcbnew.F_SilkS, "front"), (pcbnew.B_SilkS, "back")):
        ps = pcbnew.SHAPE_POLY_SET()
        items = [d for d in board.GetDrawings() if d.GetLayer() == layer]
        for fp in board.GetFootprints():
            items += [g for g in fp.GraphicalItems() if g.GetLayer() == layer]
            for t in (fp.Reference(), fp.Value()):
                if t.GetLayer() == layer and t.IsVisible():
                    items.append(t)
        for it in items:
            if isinstance(it, (pcbnew.PCB_TEXT, pcbnew.PCB_FIELD)):
                # the shape conversion of a text is its bounding box; this gives the strokes
                it.TransformTextToPolySet(ps, 0, pcbnew.FromMM(0.005), pcbnew.ERROR_INSIDE)
            else:
                it.TransformShapeToPolygon(ps, layer, 0, pcbnew.FromMM(0.005), pcbnew.ERROR_INSIDE)
        ps.Simplify()
        for i in range(ps.OutlineCount()):
            scene["silk"].append({"side": side, "rings": [ring(ps.Outline(i))] +
                                  [ring(ps.Hole(i, j)) for j in range(ps.HoleCount(i))]})

    pin_names = dict(PIN_NAMES)
    for ref, (f, sym) in LIB_SYMBOLS.items():
        pin_names[ref] = lib_pins(f, sym)

    for fp in board.GetFootprints():
        ref = fp.GetReference()
        side = "back" if fp.IsFlipped() else "front"
        for pad in fp.Pads():
            lay = pad.GetPrincipalLayer()
            sz = pad.GetSize(lay)
            shape = pad.GetShape(lay)
            item = {"ref": ref, "num": pad.GetNumber(), "net": pad.GetNetname(), "side": side, "at": P(pad.GetPosition()),
                    "w": round(mm(sz.x), 3), "h": round(mm(sz.y), 3), "rot": round(pad.GetOrientation().AsDegrees(), 2),
                    "shape": "circle" if shape == pcbnew.PAD_SHAPE_CIRCLE else "oval" if shape == pcbnew.PAD_SHAPE_OVAL else "rect"}
            if pad.HasHole():
                item["both"] = True
                d = pad.GetDrillSize()
                item["drill"] = [round(mm(d.x), 3), round(mm(d.y), 3)]
            key = "%s.%s" % (ref, pad.GetNumber())
            if key in NC["nc"]:
                item["nc"] = "no copper leaves this pad: probably not connected"
            elif key in NC["hidden"]:
                item["nc"] = "connection not visible on the outer layers (inner layer?): check with a meter"
            name = pin_names.get(ref, {}).get(pad.GetNumber())
            if name:
                item["pin"] = name
            scene["pads"].append(item)
        if ref.startswith("TP"):
            continue
        info = PARTS.get(ref, {})
        part = {"ref": ref, "side": side, "value": fp.GetValue(), "at": P(fp.GetPosition()),
                "rot": round(fp.GetOrientation().AsDegrees(), 2), **info}
        mesh = ply_mesh(ref, tmp)
        if mesh:
            part["mesh"] = mesh
        scene["parts"].append(part)
        print(ref, "mesh" if mesh else "no mesh", file=sys.stderr)
    for fp in board.GetFootprints():
        ref = fp.GetReference()
        if ref.startswith("TP"):
            for p in scene["pads"]:
                if p["ref"] == ref:
                    p["testpad"] = TESTPADS.get(ref, "Solder-bumped test pad (bed-of-nails test point)")

    with open(OUT, "w") as f:
        f.write("// Scene for viewer3d.html, exported from ledger_nano_splus.kicad_pcb by tools/export_scene.py.\n")
        f.write("window.SCENE = " + json.dumps(scene, separators=(",", ":"), ensure_ascii=False) + ";\n")
    print("wrote", OUT, os.path.getsize(OUT), "bytes,",
          {k: len(v) for k, v in scene.items() if isinstance(v, (list, dict))})


if __name__ == "__main__":
    main()
