#!/usr/bin/env python3
"""Bootstrap generator for the KiCad reconstruction of the Ledger Nano S+ board.

Builds kicad/ from the measurements taken on the stitched photos
(docs/img/stitched_*.jpg, 200 px/mm, board origin at pixel 220,220; see
tools/align/README.md). It OVERWRITES the schematic, PCB and custom libraries.

Board frame: front view, USB-C (J2) on the right, origin = top-left board
corner, +x towards USB, +y towards the bottom edge, mm.

Nets come from tools/nets.json (produced by tools/trace_nets.py from the
copper segmentation) when it exists; copper shapes from tools/copper.json.

Usage: python3 tools/gen_kicad.py   (KiCad 10 pcbnew module + ImageMagick)
"""
import base64, json, math, os, re, shutil, subprocess, sys, tempfile, uuid

import pcbnew

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "kicad")
PRJ = "ledger_nano_splus"
KILIB = "/usr/share/kicad"
FPLIB = os.path.join(OUT, PRJ + ".pretty")
SYMLIB = os.path.join(OUT, PRJ + ".kicad_sym")
OX, OY = 100.0, 100.0          # board origin in KiCad coordinates
BW, BH = 44.75, 14.23           # overall board size (mm)

# Back-side coordinates were measured on the back mosaic before the via-based
# correction; everything listed below is already corrected (front frame).


def uid():
    return str(uuid.uuid4())


# --------------------------------------------------------------------------
# Board outline (mm, clockwise from top-left). Measured on the bare-front
# segmentation; the USB-C end is an open slot (mid-mount receptacle).
def U(xc, top, depth, w):
    """U-shaped notch going down from the top edge (y=top) to y=top+depth."""
    r = w / 2
    return [("L", xc - r, top), ("L", xc - r, top + depth - r),
            ("A", xc, top + depth, xc + r, top + depth - r), ("L", xc + r, top)]


def Ub(xc, bot, depth, w):
    """U-shaped notch going up from the bottom edge."""
    r = w / 2
    return [("L", xc + r, bot), ("L", xc + r, bot - depth + r),
            ("A", xc, bot - depth, xc - r, bot - depth + r), ("L", xc - r, bot)]


SLOT_X, SLOT_Y0, SLOT_Y1 = 39.03, 2.47, 11.51     # USB-C cut-out
RC = 0.75                                          # right-end corner radius
OUTLINE = (
    [("M", 0, 0), ("L", 10.94, 0), ("L", 10.94, 0.43), ("L", 13.72, 0.43), ("L", 13.72, 1.12),
     ("L", 16.40, 1.12), ("L", 16.40, 0.41), ("L", 19.27, 0.41), ("L", 19.27, 0), ("L", 30.24, 0),
     ("L", 30.24, 0.41), ("L", 32.99, 0.41), ("L", 32.99, 1.11), ("L", 35.80, 1.11),
     ("L", 35.80, 0.41)]
    + U(39.41, 0.41, 0.55, 0.64)
    + [("L", 39.73, 0), ("L", BW - RC, 0), ("A", BW - RC * (1 - math.cos(math.pi / 4)), RC * (1 - math.cos(math.pi / 4)), BW, RC),
       ("L", BW, SLOT_Y0), ("L", SLOT_X, SLOT_Y0), ("L", SLOT_X, SLOT_Y1), ("L", BW, SLOT_Y1),
       ("L", BW, BH - RC), ("A", BW - RC * (1 - math.cos(math.pi / 4)), BH - RC * (1 - math.cos(math.pi / 4)), BW - RC, BH),
       ("L", 39.84, BH), ("L", 39.84, 14.0)]
    + Ub(39.52, 14.0, 0.70, 0.60)
    + [("L", 38.04, 14.0), ("L", 37.18, 14.0), ("L", 37.18, BH)]
    + Ub(6.95, BH, 1.22, 0.70)
    + [("L", 0, BH), ("L", 0, 0)])

# --------------------------------------------------------------------------
# Parts. pos = footprint origin in board mm, rot in degrees (KiCad, CCW).
P = []


def part(ref, fp, val, pos, rot=0, side="F", sym=None, note=""):
    P.append(dict(ref=ref, fp=fp, val=val, pos=pos, rot=rot, side=side, sym=sym, note=note))


C0402, C0603 = "Capacitor_SMD:C_0402_1005Metric", "Capacitor_SMD:C_0603_1608Metric"
R0402 = "Resistor_SMD:R_0402_1005Metric"

part("U1", PRJ + ":ST_WLCSP-24_4x6_P0.4mm", "ST33K1M5 (K460)", (9.985, 11.38), 0, sym=PRJ + ":ST33K1M5_WLCSP24",
     note="Secure element. A1 = top-right ball (silk dot); marking upside-down in this view.")
part("U2", "Package_DFN_QFN:UFQFPN-32-1EP_5x5mm_P0.5mm_EP3.5x3.5mm", "STM32F042K6U6", (19.907, 8.291), 0,
     sym="MCU_ST_STM32F0:STM32F042K6Ux", note="Main MCU. Marking F042K6 6Q23N 1693 CHN 821 A.")
part("U3", PRJ + ":SOT-23-6_Wide2.77mm", "LT3461 (LTAEB)", (3.21, 4.98), 270, sym=PRJ + ":SOT23-6_Generic",
     note="Marking LTAEB. Pin 1 top-right (silk dot, text upside down). Function TBD (L1/D6/C12 next to it: boost?).")
part("U4", "Package_DFN_QFN:QFN-24-1EP_4x4mm_P0.5mm_EP2.7x2.7mm", "STUSB4500L", (30.032, 7.634), 180,
     sym="Interface_USB:STUSB4500QTR", note="USB-C PD sink controller (marking 4500L, ST logo). Pin 1 bottom-right.")
part("U5", "Package_TO_SOT_SMD:SOT-23-5", "LDO (AD30)", (25.64, 3.73), 180, sym=PRJ + ":SOT23-5_Generic",
     note="Marking AD30 (same as the Nano S 3.0 V LDO). Pin 1 bottom-right (silk dot).")
part("Q1", "Package_TO_SOT_SMD:SOT-23", "MOSFET?", (25.14, 10.78), 90, sym=PRJ + ":SOT23_Generic",
     note="SOT-23 transistor, pin 3 at top.")
part("L1", PRJ + ":L_4.4x4.7mm_Pads4.4x1.75", "Inductor (marking N)", (8.75, 4.68), 0, sym="Device:L")
part("J1", PRJ + ":Hirose_BM20B0.8-16DS-0.4V", "Hirose BM20B(0.8)-16DS-0.4V(51)", (2.73, 6.97), 0, side="B",
     sym=PRJ + ":Conn_B2B_16")
part("J2", PRJ + ":USB_C_MidMount_NanoSPlus", "USB-C mid-mount (HRS, H1C22A)", (39.0, 7.15), 0,
     sym=PRJ + ":USB_C_MidMount")
part("SW1", PRJ + ":SW_SideTact_NanoSPlus", "SW_Push", (34.40, 2.365), 0, sym="Switch:SW_Push")
part("SW2", PRJ + ":SW_SideTact_NanoSPlus", "SW_Push", (15.00, 2.39), 0, sym="Switch:SW_Push")
part("D6", "Diode_SMD:D_SOD-123", "D", (4.89, 7.99), 0, sym="Device:D")
# SOD-523 diodes; cathode bar/dot on the silk: D2/D3/D5 cathode right, D1/D4 cathode left (rot 0 = cathode left)
for ref, xy, rot in [("D1", (33.745, 12.075), 0), ("D2", (35.26, 6.105), 180), ("D3", (35.28, 7.99), 180),
                     ("D4", (34.35, 4.33), 0), ("D5", (35.28, 9.90), 180)]:
    part(ref, "Diode_SMD:D_SOD-523", "ESD (marking P)", xy, rot, sym="Device:D")
# two-terminal passives: (ref, footprint, centre, rotation)  rot 0 = horizontal, 90 = vertical
for ref, fp, xy, rot in [
        ("R10", R0402, (1.045, 3.165), 90), ("R8", R0402, (1.005, 4.805), 90), ("C10", C0603, (5.83, 5.80), 90),
        ("C12", C0603, (2.575, 9.645), 0), ("C13", C0402, (2.745, 10.715), 0), ("R16", R0402, (5.495, 9.905), 90),
        ("R7", R0402, (9.01, 9.19), 90), ("C2", C0402, (10.175, 8.76), 90), ("C1", C0603, (11.20, 8.70), 90),
        ("R11", R0402, (4.07, 12.32), 90), ("R4", R0402, (12.51, 10.775), 0), ("R1", R0402, (12.50, 11.64), 0),
        ("R3", R0402, (14.90, 11.015), 90), ("C7", C0402, (15.875, 6.53), 0), ("C3", C0402, (15.895, 8.00), 0),
        ("C9", C0402, (15.88, 9.005), 0), ("R2", R0402, (21.08, 4.245), 90), ("C5", C0402, (21.965, 11.92), 0),
        ("C21", C0603, (23.02, 4.10), 90), ("C20", C0603, (26.175, 6.00), 0), ("R14", R0402, (26.505, 7.90), 0),
        ("R15", R0402, (26.52, 8.88), 0), ("R12", R0402, (25.655, 12.905), 0), ("R13", R0402, (30.265, 4.015), 90),
        ("C18", C0603, (28.775, 10.92), 0), ("C19", C0603, (30.84, 11.73), 90), ("C17", C0603, (32.845, 10.53), 0)]:
    part(ref, fp, "C?" if ref[0] == "C" else "R?", xy, rot, sym="Device:C" if ref[0] == "C" else "Device:R")
# pads tied to the ground pour through thermal-relief spokes on the board (not a solid flood)
THERMAL_PADS = {"U3.2"}
# back-side passives (corrected back coordinates)
# C14/C15 (0603 on the back): pads measured on the raw back close-ups at 1.2 mm pitch, 0.78 x 0.95 mm
PAD_PITCH = {"C14": (0.6, (0.78, 0.95)), "C15": (0.6, (0.78, 0.95))}
for ref, fp, xy, rot in [("C14", C0603, (6.56, 6.05), 90), ("C15", C0603, (6.60, 11.30), 90),
                         ("C16", C0402, (5.57, 11.03), 90)]:
    part(ref, fp, "C?", xy, rot, side="B", sym="Device:C")

TPS = {"TP1": [23.357, 2.932], "TP2": [13.126, 2.964], "TP3": [10.644, 2.926], "TP4": [32.779, 2.943],
       "TP5": [30.266, 2.931], "TP6": [15.749, 13.004], "TP7": [13.121, 12.998], "TP8": [13.18, 10.514],
       "TP9": [1.349, 11.022], "TP10": [10.668, 10.508], "TP11": [10.606, 7.988], "TP12": [8.089, 10.517],
       "TP13": [8.071, 8.011], "TP14": [8.098, 2.938], "TP15": [35.302, 12.978], "TP16": [25.875, 2.938],
       "TP17": [28.398, 10.502], "TP18": [28.394, 12.998], "TP19": [28.366, 7.971], "TP20": [35.294, 10.49],
       "TP21": [35.35, 2.954], "TP22": [8.067, 5.471], "TP23": [3.846, 11.026], "TP24": [25.83, 13.002],
       "TP25": [23.312, 13.011], "TP26": [20.798, 13.034], "TP27": [18.281, 13.001], "TP28": [15.786, 7.98],
       "TP29": [35.375, 5.442], "TP30": [35.356, 7.968]}
for ref, xy in TPS.items():
    part(ref, "TestPoint:TestPoint_Pad_D1.0mm", "TP", tuple(xy), 0, side="B", sym="Connector:TestPoint")
part("H2", PRJ + ":MountingHole_1.1mm_NPTH", "Hole", (1.08, 12.98), 0, sym="Mechanical:MountingHole",
     note="Owner: hole (not a fiducial).")
part("H1", PRJ + ":MountingHole_1.2mm_PTH", "Hole", (3.28, 1.51), 0, sym="Mechanical:MountingHole_Pad")

# Through vias (all seen as gold rings on the back, corrected to the front frame).
VIAS = [(0.44, 0.762), (0.512, 9.786), (0.524, 11.798), (0.838, 7.678), (1.06, 12.959), (2.098, 13.553),
        (2.728, 12.668), (2.782, 11.675), (3.046, 2.666), (4.671, 8.294), (4.787, 8.879), (4.871, 12.387),
        (4.955, 0.768), (5.266, 13.532), (5.576, 7.277), (6.559, 8.55), (6.883, 9.804), (7.262, 4.472),
        (7.401, 8.761), (8.104, 9.157), (8.206, 12.738), (8.515, 0.769), (8.542, 11.665), (8.627, 4.313),
        (9.168, 7.982), (9.263, 13.544), (10.053, 9.712), (11.566, 1.177), (11.67, 3.05), (11.744, 12.724),
        (11.82, 2.313), (11.825, 3.962), (12.202, 7.29), (12.265, 9.895), (12.4, 1.792), (12.592, 5.347),
        (12.972, 8.626), (13.696, 8.25), (14.136, 10.521), (14.348, 7.239), (14.489, 8.628), (14.794, 5.851),
        (15.502, 4.968), (15.678, 11.321), (16.145, 3.927), (16.223, 9.558), (16.246, 7.169), (16.249, 5.586),
        (16.295, 10.735), (17.016, 13.523), (17.024, 5.601), (18.671, 11.885), (18.783, 8.254), (18.792, 7.176),
        (19.89, 8.241), (19.891, 7.149), (19.945, 0.936), (20.988, 7.154), (20.999, 8.24), (21.08, 1.549),
        (22.094, 4.672), (22.22, 0.77), (22.331, 5.86), (22.878, 11.858), (23.092, 6.305), (23.092, 8.493),
        (23.13, 10.019), (23.133, 9.243), (23.205, 11.119), (24.432, 5.727), (24.459, 6.478), (24.777, 7.039),
        (25.126, 11.188), (25.371, 3.82), (25.631, 0.928), (25.986, 10.71), (26.053, 7.304), (26.875, 11.133),
        (27.104, 6.967), (27.122, 13.52), (27.403, 7.908), (28.006, 3.204), (28.655, 4.203), (28.949, 0.773),
        (28.995, 2.478), (29.178, 3.532), (29.314, 11.687), (29.54, 8.05), (30.994, 4.808), (31.387, 1.79),
        (31.616, 11.536), (31.669, 4.046), (32.157, 13.516), (32.306, 5.47), (32.446, 9.515), (32.803, 8.589),
        (33.068, 4.303), (33.097, 12.943), (33.314, 7.48), (35.197, 12.011), (35.351, 7.018), (35.604, 9.166),
        (36.291, 10.712), (36.556, 7.31), (36.59, 5.843), (36.727, 8.714),
        # solder-filled thermal vias in the U2/U4 exposed pads (seen on the back)
        (18.78, 9.33), (19.89, 9.33), (20.99, 9.33), (29.54, 7.10), (30.40, 7.10), (30.40, 8.05),
        # via-in-pad / pad-adjacent vias at back test pads
        (8.07, 10.58), (11.03, 10.54), (12.58, 12.52), (15.72, 13.08), (20.78, 13.06), (23.34, 13.05), (4.03, 11.12),
        # mask-covered via, no copper on the front: the right-button lane drops to an inner layer here
        (13.95, 4.75),
        # v120: inferred via-in-pad joining R16.1 (front) and C16.2 (back), hidden under the solder
        (5.53, 10.42)]

# v4 is the centre of hole H2 (owner), not a via; kept in VIAS so via numbers stay stable
NOT_VIAS = {(1.06, 12.959)}
NETS = {}            # filled from tools/nets.json
# Microvias F.Cu -> In1.Cu under SE balls (owner continuity + X-ray)
MICROVIAS = [((9.785, 10.38), "SE_C1"), ((9.785, 10.78), "DISP_DC"), ((9.785, 11.98), "BTN_RIGHT"), ((9.785, 11.58), "SE_RST")]

_ncf = os.path.join(ROOT, "tools", "no_connect.json")
NO_CONNECT = set(json.load(open(_ncf))["nc"]) if os.path.exists(_ncf) else set()
NETS_FILE = os.path.join(ROOT, "tools", "nets.json")
COPPER_FILE = os.path.join(ROOT, "tools", "copper.json")
TRACKS_FILE = os.path.join(ROOT, "tools", "tracks.json")


# --------------------------------------------------------------------------
def mm(v):
    return pcbnew.FromMM(v)


def V(x, y):
    return pcbnew.VECTOR2I(mm(x), mm(y))


def fp_line(fp, layer, a, b, w=0.1):
    s = pcbnew.PCB_SHAPE(fp)
    s.SetShape(pcbnew.SHAPE_T_SEGMENT)
    s.SetStart(V(*a)); s.SetEnd(V(*b))
    s.SetLayer(layer); s.SetWidth(mm(w))
    fp.Add(s)


def fp_rect(fp, layer, x0, y0, x1, y1, w=0.1):
    for a, b in [((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))]:
        fp_line(fp, layer, a, b, w)


def smd(fp, num, x, y, w, h, shape=pcbnew.PAD_SHAPE_ROUNDRECT):
    p = pcbnew.PAD(fp)
    p.SetNumber(num); p.SetShape(shape); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
    p.SetLayerSet(p.SMDMask()); p.SetSize(V(w, h)); p.SetPosition(V(x, y))
    if shape == pcbnew.PAD_SHAPE_ROUNDRECT:
        p.SetRoundRectRadiusRatio(0.25)
    fp.Add(p)
    return p


def pth(fp, num, x, y, w, h, dw, dh=None, shape=pcbnew.PAD_SHAPE_RECT):
    p = pcbnew.PAD(fp)
    p.SetNumber(num); p.SetShape(shape); p.SetAttribute(pcbnew.PAD_ATTRIB_PTH)
    p.SetLayerSet(p.PTHMask()); p.SetSize(V(w, h)); p.SetPosition(V(x, y))
    if dh and dh != dw:
        p.SetDrillShape(pcbnew.PAD_DRILL_SHAPE_OBLONG); p.SetDrillSize(V(dw, dh))
    else:
        p.SetDrillSize(V(dw, dw))
    fp.Add(p)
    return p


def new_fp(name, descr, attr=pcbnew.FP_SMD):
    fp = pcbnew.FOOTPRINT(None)
    fp.SetFPID(pcbnew.LIB_ID(PRJ, name))
    fp.SetLibDescription(descr)
    fp.SetAttributes(attr)
    fp.Reference().SetText("REF**"); fp.Reference().SetLayer(pcbnew.F_SilkS)
    fp.Value().SetText(name); fp.Value().SetLayer(pcbnew.F_Fab)
    return fp


# --------------------------------------------------------------------------
# Simple VRML models for the custom footprints
SHAPES = os.path.join(OUT, PRJ + ".3dshapes")
COL = {"black": (0.08, 0.08, 0.09), "metal": (0.75, 0.75, 0.78), "gold": (0.85, 0.68, 0.25),
       "dark": (0.18, 0.18, 0.2), "grey": (0.45, 0.45, 0.48), "brown": (0.25, 0.2, 0.18)}


def vrml(name, boxes):
    out = ["#VRML V2.0 utf8"]
    for b in boxes:
        x0, x1, y0, y1, z0, z1, c = b[:7]
        k = 1 / 2.54
        cx, cy, cz = (x0 + x1) / 2 * k, -(y0 + y1) / 2 * k, (z0 + z1) / 2 * k
        r, g, bl = COL[c]
        out.append("Transform { translation %.4f %.4f %.4f children [ Shape { appearance Appearance { material "
                   "Material { diffuseColor %.3f %.3f %.3f specularColor 0.3 0.3 0.3 shininess 0.4 } } "
                   "geometry Box { size %.4f %.4f %.4f } } ] }"
                   % (cx, cy, cz, r, g, bl, abs(x1 - x0) * k, abs(y1 - y0) * k, abs(z1 - z0) * k))
    os.makedirs(SHAPES, exist_ok=True)
    open(os.path.join(SHAPES, name + ".wrl"), "w").write("\n".join(out) + "\n")
    return "${KIPRJMOD}/%s.3dshapes/%s.wrl" % (PRJ, name)


def add_model(fp, path):
    m = pcbnew.FP_3DMODEL()
    m.m_Filename = path
    fp.Add3DModel(m)


SE_ROWS = "ABCD"


def model_bm20():
    """Hirose BM20B(0.8)-16DS-0.4V receptacle, simplified model from the Hirose drawing dimensions, ported from
    ledger_nano_x_pads/kicad/models3d.py (_btb). u runs along the connector (footprint y), v across it (x)."""
    out = []
    def box(u0, u1, v0, v1, z0, z1, col):
        out.append((v0, v1, u0, u1, z0, z1, col))
    box(-1.985, 1.985, -1.045, -.685, 0, .67, "black"); box(-1.985, 1.985, .685, 1.045, 0, .67, "black")
    box(-1.895, 1.895, -.425, .425, 0, .67, "black"); box(-2.315, 2.315, -.685, .685, 0, .14, "black")
    for s_ in (-1, 1):
        lo, hi = sorted((s_ * 2.5, s_ * 2.835)); box(lo, hi, -1.095, 1.095, 0, .8, "black")
        lo, hi = sorted((s_ * 1.985, s_ * 2.5)); box(lo, hi, -1.145, -.81, 0, .8, "black"); box(lo, hi, .81, 1.145, 0, .8, "black")
        lo, hi = sorted((s_ * 2.315, s_ * 2.5)); box(lo, hi, -.81, .81, 0, .47, "black")
        lo, hi = sorted((s_ * 2.565, s_ * 2.655)); box(lo, hi, -1.17, -1.095, 0, .1, "metal"); box(lo, hi, 1.095, 1.17, 0, .1, "metal")
    for u in (-1.4, -1.0, -.6, -.2, .2, .6, 1.0, 1.4):
        for s_ in (-1, 1):
            v = lambda a, b: sorted((s_ * a, s_ * b))
            box(u - .055, u + .055, *v(1.04, 1.17), 0, .08, "gold")
            box(u - .055, u + .055, *v(.66, 1.06), .67, .69, "gold")
            box(u - .055, u + .055, *v(.66, .69), .14, .69, "gold")
    return vrml("Hirose_BM20B0.8-16DS", out)


def build_footprints():
    if os.path.isdir(FPLIB):
        shutil.rmtree(FPLIB)
    os.makedirs(FPLIB)
    fps = []

    # U1: ST33K1M5 WLCSP-24. Drawn as placed on this board (marking upside down):
    # A1 top-right; rows A..D run right->left, ball numbers 1..6 run top->bottom.
    fp = new_fp("ST_WLCSP-24_4x6_P0.4mm",
                "ST33K1M5 secure element, 24-ball WLCSP 4x6, 0.4 mm pitch, die ~1.8x2.6 mm. Drawn in the "
                "orientation used on the Ledger Nano S+: A1 top-right, rows A-D right to left, 1-6 top to bottom.")
    for ri, r in enumerate(SE_ROWS):
        for n in range(1, 7):
            p = smd(fp, "%s%d" % (r, n), 0.6 - 0.4 * ri, -1.0 + 0.4 * (n - 1), 0.25, 0.25, pcbnew.PAD_SHAPE_CIRCLE)
    fp_rect(fp, pcbnew.F_Fab, -0.9, -1.3, 0.9, 1.3)
    fp_rect(fp, pcbnew.F_CrtYd, -1.15, -1.55, 1.15, 1.55, 0.05)
    fp_line(fp, pcbnew.F_SilkS, (1.12, -1.48), (1.12, -1.47), 0.3)    # A1 dot
    add_model(fp, vrml("ST_WLCSP24", [(-0.9, 0.9, -1.3, 1.3, 0.2, 0.5, "brown")] +
                       [(0.6 - 0.4 * i - 0.12, 0.6 - 0.4 * i + 0.12, -1.0 + 0.4 * j - 0.12, -1.0 + 0.4 * j + 0.12,
                         0, 0.2, "metal") for i in range(4) for j in range(6)]))
    fps.append(fp)

    # U3: SOT-23-6 with a wide land pattern (pad rows 2.77 mm apart, measured)
    fp = new_fp("SOT-23-6_Wide2.77mm", "SOT-23-6 as used for U3 (LTAEB): pads 0.65x1.1 mm, pitch 0.94 mm, "
                                         "pad rows 2.77 mm apart (measured on the bare board).")
    for i, y in enumerate((-0.94, 0, 0.94)):
        smd(fp, str(i + 1), -1.385, y, 1.1, 0.65)
        smd(fp, str(6 - i), 1.385, y, 1.1, 0.65)
    fp_rect(fp, pcbnew.F_Fab, -0.8, -1.45, 0.8, 1.45)
    fp_rect(fp, pcbnew.F_CrtYd, -2.1, -1.7, 2.1, 1.7, 0.05)
    add_model(fp, "${KICAD10_3DMODEL_DIR}/Package_TO_SOT_SMD.3dshapes/SOT-23-6.step")
    fps.append(fp)

    # L1: shielded power inductor, two 4.4x1.75 pads 2.98 mm apart (vertical)
    fp = new_fp("L_4.4x4.7mm_Pads4.4x1.75", "L1 power inductor (marking N), body ~4.4x4.4 mm. Pads 4.4x1.75 mm "
                                             "at y=+-1.49 mm (measured).")
    smd(fp, "1", 0, -1.49, 4.4, 1.75); smd(fp, "2", 0, 1.49, 4.4, 1.75)
    fp_rect(fp, pcbnew.F_Fab, -2.2, -2.2, 2.2, 2.2)
    fp_rect(fp, pcbnew.F_CrtYd, -2.5, -2.6, 2.5, 2.6, 0.05)
    add_model(fp, vrml("L_4.4x4.4", [(-2.2, 2.2, -2.2, 2.2, 0, 2.0, "dark"), (-1.6, 1.6, -1.6, 1.6, 2.0, 2.02, "grey")]))
    fps.append(fp)

    # SW1/SW2: side-actuated tact switch, actuator towards the top board edge (-y)
    fp = new_fp("SW_SideTact_NanoSPlus", "Side-push tact switch SW1/SW2 (Nano S+). Edge-side pads 0.85x0.55 at "
                                         "x=+-1.19 y=-0.54, rear pads 1.25x0.78 at x=+-1.03 y=+0.54 (measured). "
                                         "Actuator protrudes into the board-edge recess (-y).")
    smd(fp, "1", -1.19, -0.54, 0.85, 0.55); smd(fp, "2", 1.19, -0.54, 0.85, 0.55)
    smd(fp, "3", -1.03, 0.54, 1.25, 0.78); smd(fp, "4", 1.03, 0.54, 1.25, 0.78)
    fp_rect(fp, pcbnew.F_Fab, -1.5, -1.0, 1.5, 1.0)
    fp_rect(fp, pcbnew.F_Fab, -0.5, -1.6, 0.5, -1.0)
    fp_rect(fp, pcbnew.F_CrtYd, -1.9, -1.8, 1.9, 1.2, 0.05)
    add_model(fp, vrml("SW_SideTact_NanoSPlus", [(-1.5, 1.5, -1.0, 1.0, 0, 1.0, "metal"),
                                                 (-0.4, 0.4, -1.5, -1.0, 0.3, 0.8, "black")]))
    fps.append(fp)

    # J1: Hirose BM20B(0.8)-16DS-0.4V(51) receptacle (display), same part as the Nano X display connector
    # (../ledger_nano_x_pads/DISPLAY.md). Hirose recommended land pattern; pin numbers follow that repo's
    # convention: odd = row A (x = -1.09), even = row B, position 1 at y = -1.4.
    fp = new_fp("Hirose_BM20B0.8-16DS-0.4V",
                "Hirose BM20B(0.8)-16DS-0.4V(51) board-to-board receptacle, 16 contacts, 0.4 mm pitch, 0.8 mm mated "
                "height (display flex). Recommended layout: signal pads 0.42x0.23 at x=+-1.09, hold-downs 0.75x0.30 at "
                "(+-0.925, +-2.61). Pins: odd = row A, even = row B, as in ledger_nano_x_pads/DISPLAY.md.")
    for i in range(8):
        y = -1.4 + 0.4 * i
        smd(fp, str(2 * i + 1), -1.09, y, 0.42, 0.23, pcbnew.PAD_SHAPE_RECT)
        smd(fp, str(2 * i + 2), 1.09, y, 0.42, 0.23, pcbnew.PAD_SHAPE_RECT)
    for x in (-0.925, 0.925):
        for y in (-2.61, 2.61):
            smd(fp, "MP", x, y, 0.75, 0.30, pcbnew.PAD_SHAPE_RECT)
    fp_rect(fp, pcbnew.F_Fab, -1.15, -2.84, 1.15, 2.84)
    fp_rect(fp, pcbnew.F_CrtYd, -1.6, -3.1, 1.6, 3.1, 0.05)
    add_model(fp, model_bm20())
    fps.append(fp)

    # J2: USB-C mid-mount. Origin at (39.0, 7.15) on the board.
    fp = new_fp("USB_C_MidMount_NanoSPlus",
                "USB-C mid-mount receptacle (Hirose, marking H1C22A) in a 9.04 mm board slot. Front: 20 SMT pads "
                "0.48x0.28 at 0.4 mm pitch (x=-1.59) plus 2 larger end pads; back: 6 plated through pins at "
                "0.8 mm pitch (x=-0.58); 4 oblong shell legs. Pad numbering arbitrary (top to bottom).",
                attr=0)
    for i in range(20):
        smd(fp, str(i + 1), -1.59, 3.385 + 0.4 * i - 7.15, 0.48, 0.28)
    smd(fp, "E1", -1.40, 2.635 - 7.15, 0.36, 0.52); smd(fp, "E2", -1.40, 11.735 - 7.15, 0.36, 0.52)
    for i in range(6):
        pth(fp, "B%d" % (i + 1), -0.58, 5.10 + 0.8 * i - 7.15, 0.7, 0.7, 0.35)
    for x, y in ((38.085, 1.64), (43.0, 1.64), (38.08, 12.56), (42.96, 12.56)):
        pth(fp, "SH", x - 39.0, y - 7.15, 2.35, 1.2, 1.7, 0.6, pcbnew.PAD_SHAPE_OVAL)
    fp_rect(fp, pcbnew.F_Fab, -0.4, -4.47, 7.1, 4.47)
    fp_rect(fp, pcbnew.F_CrtYd, -2.0, -6.2, 7.3, 6.2, 0.05)
    add_model(fp, vrml("USB_C_MidMount", [(0.0, 7.0, -4.47, 4.47, -1.6, 1.6, "metal"),
                                          (-1.0, 0.0, -4.6, 4.6, 0.0, 1.0, "black")]))
    fps.append(fp)

    fp = new_fp("MountingHole_1.1mm_NPTH", "Non-plated hole, 1.1 mm (measured on the photos).", attr=0)
    h = pcbnew.PAD(fp); h.SetAttribute(pcbnew.PAD_ATTRIB_NPTH); h.SetShape(pcbnew.PAD_SHAPE_CIRCLE)
    h.SetLayerSet(h.UnplatedHoleMask()); h.SetSize(V(1.1, 1.1)); h.SetDrillSize(V(1.1, 1.1)); fp.Add(h)
    fps.append(fp)

    fp = new_fp("MountingHole_1.2mm_PTH", "Plated mounting hole, 1.2 mm drill, 1.6 mm ring (measured).", attr=0)
    pth(fp, "1", 0, 0, 1.6, 1.6, 1.2, shape=pcbnew.PAD_SHAPE_CIRCLE)
    fps.append(fp)

    io = pcbnew.PCB_IO_MGR.FindPlugin(pcbnew.PCB_IO_MGR.KICAD_SEXP)
    for fp in fps:
        io.FootprintSave(FPLIB, fp)


# --------------------------------------------------------------------------
# Symbols
def sym_text(name, pins_left, pins_right, w=10.16, descr="", ref="U", fp=""):
    n = max(len(pins_left), len(pins_right))
    h = (n + 1) * 2.54
    top = round(h / 2 / 1.27) * 1.27
    out = ['\t(symbol "%s"' % name, '\t\t(pin_names (offset 1.016))', '\t\t(exclude_from_sim no)',
           '\t\t(in_bom yes)', '\t\t(on_board yes)']
    for k, v, y in [("Reference", ref, top + 1.27), ("Value", name, -top - 1.27)]:
        out.append('\t\t(property "%s" "%s" (at 0 %.2f 0) (effects (font (size 1.27 1.27))))' % (k, v, y))
    out.append('\t\t(property "Footprint" "%s" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))' % fp)
    out.append('\t\t(property "Datasheet" "" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))')
    out.append('\t\t(property "Description" "%s" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))' % descr)
    out.append('\t\t(symbol "%s_0_1" (rectangle (start %.2f %.2f) (end %.2f %.2f) '
               '(stroke (width 0.254) (type default)) (fill (type background))))' % (name, -w / 2, top, w / 2, -top))
    out.append('\t\t(symbol "%s_1_1"' % name)
    for side, pins in [(-1, pins_left), (1, pins_right)]:
        for i, (num, pname, et) in enumerate(pins):
            y = top - 2.54 * (i + 1)
            x = side * (w / 2 + 2.54)
            out.append('\t\t\t(pin %s line (at %.2f %.2f %d) (length 2.54) (name "%s" (effects (font (size 1.27 1.27)))) '
                       '(number "%s" (effects (font (size 1.27 1.27)))))' % (et, x, y, 0 if side < 0 else 180, pname, num))
    out.append('\t\t)')
    out.append('\t\t(embedded_fonts no)')
    out.append('\t)')
    return "\n".join(out)


SE_FUNC = {"B1": ("VCC", "power_in"), "D1": ("GND", "power_in")}  # measured
for b in ("A1", "A2", "A5", "A6", "B2", "B3", "B4", "B5", "B6", "C6", "D6"):
    SE_FUNC[b] = ("GND", "power_in")


def build_symbols():
    balls = ["%s%d" % (r, n) for r in SE_ROWS for n in range(1, 7)]
    sig = [b for b in balls if b not in SE_FUNC]
    pwr = [b for b in balls if b in SE_FUNC]
    left = [(b, b, "bidirectional") for b in sig]
    right = [(b, SE_FUNC[b][0], "passive" if SE_FUNC[b][0] == "GND" and b != "D1" else SE_FUNC[b][1]) for b in pwr]
    syms = [
        sym_text("ST33K1M5_WLCSP24", left, right, w=12.7,
                 descr="ST33K1M5 secure MCU (maskset K460), WLCSP-24. B1=VCC and D1=GND measured; all 12 GND balls "
                       "confirmed joined on the chip RDL. Signal balls unnamed (see docs/secure_element.md).",
                 fp=PRJ + ":ST_WLCSP-24_4x6_P0.4mm"),
        sym_text("SOT23-6_Generic", [("1", "P1", "passive"), ("2", "P2", "passive"), ("3", "P3", "passive")],
                 [("6", "P6", "passive"), ("5", "P5", "passive"), ("4", "P4", "passive")],
                 descr="SOT-23-6 IC, marking LTAEB. Function unknown.", fp=PRJ + ":SOT-23-6_Wide2.77mm"),
        sym_text("SOT23-5_Generic", [("1", "P1", "passive"), ("2", "P2", "passive"), ("3", "P3", "passive")],
                 [("5", "P5", "passive"), ("4", "P4", "passive")],
                 descr="SOT-23-5 regulator, marking AD30 (likely 3.0 V LDO).", fp="Package_TO_SOT_SMD:SOT-23-5"),
        sym_text("SOT23_Generic", [("1", "P1", "passive"), ("2", "P2", "passive")], [("3", "P3", "passive")],
                 ref="Q", descr="SOT-23 transistor, type unknown.", fp="Package_TO_SOT_SMD:SOT-23"),
        sym_text("Conn_B2B_16", [(str(n), nm, "passive") for n, nm in (("1", "MOSI"), ("3", "VDD"), ("5", "D/C#"),
                 ("7", "GND"), ("9", "VCOMH"), ("11", "VDD"), ("13", "NC"), ("15", "NC"))],
                 [(str(n), nm, "passive") for n, nm in (("2", "GND"), ("4", "SCLK"), ("6", "RES#"), ("8", "CS#"),
                 ("10", "IREF"), ("12", "VCC"), ("14", "NC"), ("16", "NC"))] + [("MP", "MP", "passive")],
                 ref="J", descr="Hirose BM20B(0.8)-16DS-0.4V(51), display. Pin names from the Nano X (ledger_nano_x_pads/DISPLAY.md), same part and pin-1/GND end found here; not verified on the S+.", fp=PRJ + ":Hirose_BM20B0.8-16DS-0.4V"),
        sym_text("USB_C_MidMount", [(str(i + 1), "T%d" % (i + 1), "passive") for i in range(20)] +
                 [("E1", "E1", "passive"), ("E2", "E2", "passive")],
                 [("B%d" % (i + 1), "B%d" % (i + 1), "passive") for i in range(6)] + [("SH", "SHIELD", "passive")],
                 w=12.7, ref="J", descr="USB-C mid-mount receptacle, pads numbered as found (contact mapping TBD).",
                 fp=PRJ + ":USB_C_MidMount_NanoSPlus"),
    ]
    with open(SYMLIB, "w") as f:
        f.write('(kicad_symbol_lib\n\t(version 20251024)\n\t(generator "gen_kicad.py")\n\t(generator_version "10.0")\n')
        f.write("\n".join(syms))
        f.write("\n)\n")


# --------------------------------------------------------------------------
def sexpr_block(text, start):
    depth, i, instr = 0, start, False
    while True:
        c = text[i]
        if instr:
            if c == "\\":
                i += 1
            elif c == '"':
                instr = False
        elif c == '"':
            instr = True
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
        i += 1


_libcache = {}


def lib_symbol(libid):
    lib, name = libid.split(":")
    path = SYMLIB if lib == PRJ else os.path.join(KILIB, "symbols", lib + ".kicad_sym")
    if path not in _libcache:
        _libcache[path] = open(path).read()
    text = _libcache[path]
    idx = text.find('(symbol "%s"' % name)
    blk = sexpr_block(text, idx)
    m = re.search(r'\(extends "([^"]+)"\)', blk)
    if m:
        base = lib_symbol(lib + ":" + m.group(1))
        base = base.replace('(symbol "%s:%s"' % (lib, m.group(1)), '(symbol "%s"' % libid, 1)
        base = base.replace('"%s_' % m.group(1), '"%s_' % name)
        return base
    return blk.replace('(symbol "%s"' % name, '(symbol "%s"' % libid, 1)


def sym_pins(block):
    pins = []
    for m in re.finditer(r'\(pin \w+ \w+\s*\(at ([-\d.]+) ([-\d.]+) ([-\d.]+)\).*?\(number "([^"]*)"', block, re.S):
        pins.append((m.group(4), float(m.group(1)), float(m.group(2)), int(float(m.group(3)))))
    return pins


def build_schematic(sym_uuids):
    root = uid()
    used = sorted(set(p["sym"] for p in P))
    libs = {s: lib_symbol(s) for s in used}
    pinnet = {(r, n): net for net, pins in NETS.items() for r, n in pins}
    layout = {"U2": (90, 90), "U1": (40, 80), "U4": (190, 90), "U5": (150, 40), "U3": (40, 150), "Q1": (150, 150),
              "J2": (260, 90), "J1": (40, 210), "L1": (80, 150), "SW1": (230, 160), "SW2": (230, 175)}
    others = [p for p in P if p["ref"] not in layout]
    others.sort(key=lambda p: (re.sub(r"\d", "", p["ref"]), int(re.sub(r"\D", "", p["ref"]) or 0)))
    for i, p in enumerate(others):
        layout[p["ref"]] = (90 + 15 * (i % 16), 200 + 22 * (i // 16))
    out = ['(kicad_sch', '\t(version 20250114)', '\t(generator "gen_kicad.py")', '\t(generator_version "9.0")',
           '\t(uuid "%s")' % root, '\t(paper "A2")',
           '\t(title_block (title "Ledger Nano S+ - reconstruction") (comment 1 "Generated from photos; see docs/kicad.md"))',
           '\t(lib_symbols']
    for s in used:
        out.append(libs[s])
    out.append('\t)')
    for p in P:
        sx, sy = layout[p["ref"]]
        sx, sy = round(sx / 1.27) * 1.27, round(sy / 1.27) * 1.27
        pins = sym_pins(libs[p["sym"]])
        out.append('\t(symbol (lib_id "%s") (at %.2f %.2f 0) (unit 1) (exclude_from_sim no) (in_bom yes) '
                   '(on_board yes) (dnp no) (uuid "%s")' % (p["sym"], sx, sy, sym_uuids[p["ref"]]))
        for k, v, dy in [("Reference", p["ref"], -6), ("Value", p["val"], 6), ("Footprint", p["fp"], 0)]:
            hide = " (hide yes)" if k == "Footprint" else ""
            out.append('\t\t(property "%s" "%s" (at %.2f %.2f 0) (effects (font (size 1.27 1.27))%s))'
                       % (k, v, sx, sy + dy, hide))
        if p["note"]:
            out.append('\t\t(property "Note" "%s" (at %.2f %.2f 0) (effects (font (size 1.27 1.27)) (hide yes)))'
                       % (p["note"], sx, sy))
        for num in sorted(set(n for n, *_ in pins)):
            out.append('\t\t(pin "%s" (uuid "%s"))' % (num, uid()))
        out.append('\t\t(instances (project "%s" (path "/%s" (reference "%s") (unit 1))))' % (PRJ, root, p["ref"]))
        out.append('\t)')
        seen = set()
        for num, px, py, ang in pins:
            net = pinnet.get((p["ref"], num))
            if not net or (num, px, py) in seen:
                continue
            seen.add((num, px, py))
            lang = {0: 180, 180: 0, 90: 270, 270: 90}[ang]
            just = "right" if lang in (180, 270) else "left"
            out.append('\t(label "%s" (at %.2f %.2f %d) (effects (font (size 1.27 1.27)) (justify %s bottom)) (uuid "%s"))'
                       % (net, sx + px, sy - py, lang, just, uid()))
    out.append('\t(sheet_instances (path "/" (page "1")))')
    out.append('\t(embedded_fonts no)')
    out.append(')')
    with open(os.path.join(OUT, PRJ + ".kicad_sch"), "w") as f:
        f.write("\n".join(out) + "\n")


# --------------------------------------------------------------------------
def load_fp(fpid):
    lib, name = fpid.split(":")
    path = FPLIB if lib == PRJ else os.path.join(KILIB, "footprints", lib + ".pretty")
    fp = pcbnew.FootprintLoad(path, name)
    if fp is None:
        sys.exit("footprint not found: " + fpid)
    fp.SetFPID(pcbnew.LIB_ID(lib, name))
    return fp


def add_outline(board):
    cur = None
    for seg in OUTLINE:
        if seg[0] == "M":
            cur = seg[1:]
            continue
        s = pcbnew.PCB_SHAPE(board)
        s.SetLayer(pcbnew.Edge_Cuts); s.SetWidth(mm(0.05))
        if seg[0] == "L":
            s.SetShape(pcbnew.SHAPE_T_SEGMENT)
            s.SetStart(V(OX + cur[0], OY + cur[1])); s.SetEnd(V(OX + seg[1], OY + seg[2]))
            cur = seg[1:3]
        else:
            s.SetShape(pcbnew.SHAPE_T_ARC)
            s.SetArcGeometry(V(OX + cur[0], OY + cur[1]), V(OX + seg[1], OY + seg[2]), V(OX + seg[3], OY + seg[4]))
            cur = seg[3:5]
        board.Add(s)


MODEL_SUB = {"U2": "Package_DFN_QFN.3dshapes/QFN-32-1EP_5x5mm_P0.5mm_EP3.45x3.45mm.step"}


def build_pcb(sym_uuids, with_copper=True):
    board = pcbnew.BOARD()
    board.SetCopperLayerCount(4)   # X-ray: a middle layer carries a few SE links (microvias at the balls)
    ls = board.GetEnabledLayers()
    for l in (pcbnew.User_1, pcbnew.User_2, pcbnew.User_3):
        ls.AddLayer(l)
    board.SetEnabledLayers(ls)
    board.SetLayerName(pcbnew.User_1, "User.PhotoFront")
    board.SetLayerName(pcbnew.User_2, "User.PhotoBack")
    board.SetLayerName(pcbnew.User_3, "User.PhotoFrontBare")
    add_outline(board)

    nets = {}
    allnets = set(NETS)
    copper = json.load(open(COPPER_FILE)) if (with_copper and os.path.exists(COPPER_FILE)) else {}
    for c in copper.get("polys", []):
        if c.get("net"):
            allnets.add(c["net"])
    for v in copper.get("vias", []):
        if v.get("net"):
            allnets.add(v["net"])
    tracks = json.load(open(TRACKS_FILE)) if (with_copper and os.path.exists(TRACKS_FILE)) else []
    for t in tracks:
        if t.get("net"):
            allnets.add(t["net"])
    for n in sorted(allnets):
        ni = pcbnew.NETINFO_ITEM(board, n)
        board.Add(ni)
        nets[n] = ni
    pinnet = {(r, num): n for n, pins in NETS.items() for r, num in pins}

    for p in P:
        fp = load_fp(p["fp"])
        if p["ref"] in PAD_PITCH:                # measured land pattern differs from the library one
            half, size = PAD_PITCH[p["ref"]]
            for pd in fp.Pads():
                sx = -1 if pd.GetPosition().x < 0 else 1
                pd.SetPosition(V(sx * half, 0)); pd.SetSize(V(*size))
        fp.SetReference(p["ref"]); fp.SetValue(p["val"])
        fp.SetPath(pcbnew.KIID_PATH("/" + sym_uuids[p["ref"]]))
        fp.SetSheetname("Root"); fp.SetSheetfile(PRJ + ".kicad_sch")
        fp.SetOrientationDegrees(p["rot"])
        fp.SetPosition(V(OX + p["pos"][0], OY + p["pos"][1]))
        board.Add(fp)
        if p["side"] == "B":
            fp.Flip(fp.GetPosition(), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)
        for pd in fp.Pads():
            n = pinnet.get((p["ref"], pd.GetNumber()))
            if n:
                pd.SetNet(nets[n])
            elif "%s.%s" % (p["ref"], pd.GetNumber()) in NO_CONNECT:
                pd.SetPinType("no_connect")
            if "%s.%s" % (p["ref"], pd.GetNumber()) in THERMAL_PADS:   # photographed with thermal-relief spokes
                pd.SetLocalZoneConnection(pcbnew.ZONE_CONNECTION_THERMAL)
                pd.SetLocalThermalSpokeWidthOverride(mm(0.25)); pd.SetThermalGap(mm(0.12))
        if p["ref"] in MODEL_SUB:
            fp.Models()[0].m_Filename = "${KICAD10_3DMODEL_DIR}/" + MODEL_SUB[p["ref"]]
        fp.Reference().SetLayer(pcbnew.F_Fab if p["side"] == "F" else pcbnew.B_Fab)
        if p["ref"].startswith("TP") or p["ref"] in ("H1", "H2"):
            for it in list(fp.GraphicalItems()):
                if it.GetLayer() in (pcbnew.F_SilkS, pcbnew.B_SilkS):
                    fp.Remove(it)

    vianet = {tuple(v["xy"]): v.get("net") for v in copper.get("vias", [])}
    vn_file = os.path.join(ROOT, "tools", "via_nets.json")
    if with_copper and os.path.exists(vn_file):
        for k, n in json.load(open(vn_file)).items():
            vianet[VIAS[int(k[1:])]] = n
            if n not in nets:
                ni = pcbnew.NETINFO_ITEM(board, n); board.Add(ni); nets[n] = ni
    for x, y in VIAS:
        if (x, y) in NOT_VIAS:
            continue
        v = pcbnew.PCB_VIA(board)
        v.SetPosition(V(OX + x, OY + y)); v.SetWidth(mm(0.5)); v.SetDrill(mm(0.25))
        v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
        n = vianet.get((x, y))
        if n:
            v.SetNet(nets[n])
        board.Add(v)

    # Microvias F.Cu -> In1.Cu in the SE ball pads (hidden under the solder; X-ray + owner continuity)
    for (x, y), n in MICROVIAS:
        v = pcbnew.PCB_VIA(board)
        v.SetViaType(pcbnew.VIATYPE_MICROVIA)
        v.SetPosition(V(OX + x, OY + y)); v.SetLayerPair(pcbnew.F_Cu, pcbnew.In1_Cu)
        v.SetWidth(mm(0.2)); v.SetDrill(mm(0.1))
        if n in nets:
            v.SetNet(nets[n])
        board.Add(v)

    # Tracks converted from the hand-drawn trace layers (tools/strokes_to_tracks.py)
    for t in tracks:
        for a, b in zip(t["pts"][:-1], t["pts"][1:]):
            tr = pcbnew.PCB_TRACK(board)
            tr.SetStart(V(OX + a[0], OY + a[1])); tr.SetEnd(V(OX + b[0], OY + b[1]))
            tr.SetWidth(mm(t.get("w", 0.15))); tr.SetLayer({"F": pcbnew.F_Cu, "B": pcbnew.B_Cu, "I": pcbnew.In1_Cu}[t["layer"]])
            if t.get("net"):
                tr.SetNet(nets[t["net"]])
            board.Add(tr)

    # Copper traced from the photos: one filled polygon per copper island (non-GND nets)
    for c in copper.get("polys", []):
        s = pcbnew.PCB_SHAPE(board)
        s.SetShape(pcbnew.SHAPE_T_POLY)
        s.SetFilled(True); s.SetWidth(0)
        s.SetLayer(pcbnew.F_Cu if c["layer"] == "F" else pcbnew.B_Cu)
        s.SetPolyPoints([V(OX + x, OY + y) for x, y in c["pts"]])
        s.SetNet(nets[c["net"]])
        board.Add(s)

    # Silkscreen as photographed (tools/extract_silk.py): every printed label, TP numbers, codes, outlines
    silk_file = os.path.join(ROOT, "tools", "silk.json")
    if os.path.exists(silk_file):
        for sp in json.load(open(silk_file)):
            ps = pcbnew.SHAPE_POLY_SET()
            ps.NewOutline()
            for x, y in sp["outline"]:
                ps.Append(mm(OX + x), mm(OY + y))
            for h in sp["holes"]:
                ps.NewHole()
                for x, y in h:
                    ps.Append(mm(OX + x), mm(OY + y), 0, 0)
            sh = pcbnew.PCB_SHAPE(board)
            sh.SetShape(pcbnew.SHAPE_T_POLY); sh.SetFilled(True); sh.SetWidth(0)
            sh.SetLayer(pcbnew.F_SilkS if sp["layer"] == "F" else pcbnew.B_SilkS)
            sh.SetPolyShape(ps)
            board.Add(sh)
        for fp in board.GetFootprints():          # the photographed silk replaces the footprints' own
            for it in list(fp.GraphicalItems()):
                if it.GetLayer() in (pcbnew.F_SilkS, pcbnew.B_SilkS):
                    fp.Remove(it)

    if "GND" in nets:
        for layer in (pcbnew.F_Cu, pcbnew.B_Cu):
            z = pcbnew.ZONE(board)
            z.SetLayer(layer); z.SetNet(nets["GND"])
            ol = z.Outline(); ol.NewOutline()
            for x, y in ((0, 0), (BW, 0), (BW, BH), (0, BH)):
                ol.Append(V(OX + x, OY + y))
            z.SetLocalClearance(mm(0.12)); z.SetMinThickness(mm(0.1))
            z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
            z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)   # unstitched fill slivers
            board.Add(z)

    ds = board.GetDesignSettings()
    ds.m_TrackMinWidth = mm(0.08); ds.m_MinClearance = mm(0.08)
    ds.m_MinThroughDrill = mm(0.2); ds.m_HoleClearance = mm(0.1); ds.m_CopperEdgeClearance = mm(0.1)
    ds.m_HoleToHoleMin = mm(0.2)
    ds.m_ViasMinAnnularWidth = mm(0.05); ds.m_ViasMinSize = mm(0.2)
    ds.m_MicroViasMinSize = mm(0.2); ds.m_MicroViasMinDrill = mm(0.1)
    nc = ds.m_NetSettings.GetDefaultNetclass(); nc.SetuViaDiameter(mm(0.2)); nc.SetuViaDrill(mm(0.1))
    path = os.path.join(OUT, PRJ + ".kicad_pcb")
    board.Save(path)
    if "GND" in nets:
        b2 = pcbnew.LoadBoard(path)
        pcbnew.ZONE_FILLER(b2).Fill(b2.Zones())
        b2.Save(path)
    return path


STACKUP = """\t\t(stackup
\t\t\t(layer "F.SilkS" (type "Top Silk Screen") (color "White"))
\t\t\t(layer "F.Paste" (type "Top Solder Paste"))
\t\t\t(layer "F.Mask" (type "Top Solder Mask") (color "Green") (thickness 0.01))
\t\t\t(layer "F.Cu" (type "copper") (thickness 0.035))
\t\t\t(layer "dielectric 1" (type "core") (thickness 0.71) (material "FR4") (epsilon_r 4.5) (loss_tangent 0.02))
\t\t\t(layer "B.Cu" (type "copper") (thickness 0.035))
\t\t\t(layer "B.Mask" (type "Bottom Solder Mask") (color "Green") (thickness 0.01))
\t\t\t(layer "B.Paste" (type "Bottom Solder Paste"))
\t\t\t(layer "B.SilkS" (type "Bottom Silk Screen") (color "White"))
\t\t\t(copper_finish "ENIG")
\t\t\t(dielectric_constraints no)
\t\t)
"""


def prep_images():
    """Crop the stitched images (200 px/mm, origin at 220,220) to the board + 1 mm, 60 px/mm."""
    res = 60.0
    W, H = int(round((BW + 2) * res)), int(round((BH + 2) * res))
    tmp = tempfile.mkdtemp()
    out = []
    for name, layer in (("stitched_front", "User.1"), ("stitched_back", "User.2"), ("stitched_front_bare", "User.3")):
        o = os.path.join(tmp, name + ".jpg")
        subprocess.check_call(["magick", os.path.join(ROOT, "docs/img", name + ".jpg"), "-crop",
                               "%dx%d+%d+%d" % ((BW + 2) * 200, (BH + 2) * 200, 20, 20), "+repage",
                               "-resize", "%dx%d!" % (W, H), "-quality", "85", o])
        out.append((o, layer, res))
    return out


def add_images(pcb_path, imgs):
    blocks = []
    for path, layer, res in imgs:
        scale = 300.0 / (res * 25.4)
        data = base64.b64encode(open(path, "rb").read()).decode()
        lines = "\n".join('\t\t\t"%s"' % data[i:i + 76] for i in range(0, len(data), 76))
        blocks.append('\t(image (at %.3f %.3f) (layer "%s") (scale %.6f) (locked yes) (uuid "%s")\n\t\t(data\n%s\n\t\t)\n\t)'
                      % (OX + BW / 2, OY + BH / 2, layer, scale, uid(), lines))
    txt = open(pcb_path).read().rstrip()
    txt = txt.replace("(thickness 1.6)", "(thickness 0.8)", 1)
    txt = txt.replace("\t(setup\n", "\t(setup\n" + STACKUP, 1)
    txt = txt[:-1] + "\n".join(blocks) + "\n)\n"
    open(pcb_path, "w").write(txt)


def main():
    os.makedirs(OUT, exist_ok=True)
    if os.path.exists(NETS_FILE):
        NETS.update({k: [tuple(x) for x in v] for k, v in json.load(open(NETS_FILE)).items()})
    build_footprints()
    build_symbols()
    with open(os.path.join(OUT, "fp-lib-table"), "w") as f:
        f.write('(fp_lib_table\n\t(version 7)\n\t(lib (name "%s") (type "KiCad") (uri "${KIPRJMOD}/%s.pretty") (options "") (descr "Ledger Nano S+ custom footprints"))\n)\n' % (PRJ, PRJ))
    with open(os.path.join(OUT, "sym-lib-table"), "w") as f:
        f.write('(sym_lib_table\n\t(version 7)\n\t(lib (name "%s") (type "KiCad") (uri "${KIPRJMOD}/%s.kicad_sym") (options "") (descr "Ledger Nano S+ custom symbols"))\n)\n' % (PRJ, PRJ))
    pro = os.path.join(OUT, PRJ + ".kicad_pro")
    if not os.path.exists(pro):
        shutil.copy(os.path.join(KILIB, "template", "kicad.kicad_pro"), pro)
    sym_uuids = {p["ref"]: uid() for p in P}
    build_schematic(sym_uuids)
    pcb = build_pcb(sym_uuids, with_copper="--no-copper" not in sys.argv)
    if "--no-images" not in sys.argv:
        add_images(pcb, prep_images())
    print("ok:", pcb)


if __name__ == "__main__":
    main()
