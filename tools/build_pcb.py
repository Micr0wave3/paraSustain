"""Build hardware/paraSustain.kicad_pcb (+ .kicad_pro) from the schematic. Run with KiCad's python:
   "C:\\Program Files\\KiCad\\10.0\\bin\\python.exe" tools/build_pcb.py [--no-route]
"""
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kicadcli  # noqa: E402

import pcbnew  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HW = os.path.join(ROOT, "hardware")
SCH = os.path.join(HW, "paraSustain.kicad_sch")
PCB = os.path.join(HW, "paraSustain.kicad_pcb")
PRO = os.path.join(HW, "paraSustain.kicad_pro")
FP_DIR = r"C:\Program Files\KiCad\10.0\share\kicad\footprints"

# Board outline in mm; placement coordinates below are relative to its top-left corner.
OX, OY = 100.0, 100.0
W, H = 67.0, 40.0
CORNER_R = 1.0

# Design rules (JLCPCB 4-layer standard process).
RULES = {"clearance": 0.13, "track": 0.2, "via_d": 0.6, "via_drill": 0.3, "power_track": 0.4,
         "min_clearance": 0.127, "min_track": 0.127, "edge_clearance": 0.3}

# Nets identified by a member pin, so scripts can name them although the schematic has no labels.
ROLE_PIN = {"GND": "J1.2", "VBAT": "J1.1", "VIN": "U1.3", "V5": "L1.2", "SW": "L1.1", "V3V3": "U2.5",
            "V1V1": "U6.45", "VBUS": "J6.A4", "VLDO": "U2.1", "VA": "U4.3", "DRV_P": "J3.1",
            "DRV_N": "J3.2", "AMP_P": "U5.9", "AMP_N": "U5.10"}
POWER_ROLES = ("GND", "VBAT", "VIN", "V5", "SW", "V3V3", "VBUS", "VLDO", "DRV_P", "DRV_N", "AMP_P", "AMP_N")

# ref: (x, y, rotation in degrees CCW), all parts on the top side.
PLACEMENT = {
    # MCU, flash, USB
    "U6": (29.3, 21.5, 0),
    "U7": (23.8, 11.0, 90),
    "C55": (19.8, 8.5, 180),
    "R42": (19.6, 13.5, 0),
    "R43": (19.6, 12.3, 180),
    "SW2": (14.3, 10.5, 180),
    "C40": (24.1, 18.9, 180),
    "C52": (24.1, 17.7, 180),
    "C41": (24.1, 22.5, 180),
    "C42": (29.2, 27.4, 270),
    "C48": (30.3, 27.4, 270),
    "C43": (34.1, 26.4, 270),
    "C44": (34.4, 17.8, 0),
    "C49": (28.8, 15.8, 90),
    "C45": (29.8, 15.8, 90),
    "C47": (31.8, 15.8, 90),
    "C50": (32.8, 15.8, 90),
    "C51": (33.8, 15.8, 90),
    "J6": (37.3, 3.65, 180),
    "U8": (36.8, 12.5, 270),
    "R46": (32.4, 11.0, 0),
    "R47": (32.4, 12.0, 0),
    "R44": (43.6, 7.5, 90),
    "R45": (34.4, 9.9, 180),
    "Y1": (24.4, 28.4, 0),
    "C53": (27.5, 27.5, 0),
    "R40": (21.3, 27.55, 270),
    "C54": (21.3, 29.5, 270),
    "SW1": (23.8, 34.1, 0),
    "J5": (29.3, 32.5, 0),
    "R41": (32.2, 29.0, 90),
    # controls
    "RN1": (35.8, 22.5, 0),
    "RN2": (38.4, 20.1, 0),
    "J4": (56.3, 35.0, 90),
    "C8": (36.8, 18.2, 0),
    "R2": (36.8, 17.0, 0),
    "R1": (38.8, 17.0, 0),
    # power
    "J1": (53.8, 4.3, 0),
    "D1": (49.6, 4.5, 0),
    "C1": (49.1, 6.9, 0),
    "U1": (49.3, 10.1, 0),
    "C2": (49.3, 12.7, 0),
    "C3": (51.9, 9.5, 270),
    "L1": (54.8, 10.7, 0),
    "C5": (58.4, 10.9, 90),
    "C4": (54.8, 14.5, 0),
    "U2": (44.7, 12.2, 0),
    "D2": (40.6, 13.1, 0),
    "C6": (44.4, 15.1, 0),
    "C7": (48.2, 15.1, 0),
    # driver amp
    "U5": (37.8, 33.7, 0),
    "FB3": (41.8, 32.8, 180),
    "FB2": (41.8, 34.5, 180),
    "J3": (47.3, 34.1, 0),
    "C32": (44.1, 35.3, 270),
    "C33": (52.6, 34.1, 270),
    "C31": (38.3, 36.7, 0),
    "C30": (33.9, 36.3, 0),
    # analog front end + ADC
    "J2": (5.4, 19.5, 270),
    "U3": (12.8, 28.0, 0),
    "C10": (8.4, 22.9, 270),
    "R10": (8.4, 25.1, 270),
    "R11": (8.4, 29.1, 90),
    "C13": (10.4, 31.5, 0),
    "R14": (12.8, 31.5, 0),
    "R15": (15.6, 31.5, 90),
    "C16": (11.8, 34.1, 180),
    "R18": (15.0, 34.1, 180),
    "R19": (14.4, 35.6, 0),
    "R12": (10.8, 24.5, 90),
    "C11": (10.8, 22.1, 90),
    "R13": (9.4, 23.1, 90),
    "R16": (14.8, 24.5, 90),
    "C14": (14.8, 22.1, 90),
    "R17": (13.2, 23.1, 90),
    "C12": (15.0, 16.1, 90),
    "C15": (16.1, 16.1, 90),
    "C17": (17.1, 27.1, 270),
    "U4": (19.4, 18.9, 90),
    "C20": (15.5, 19.3, 90),
    "C21": (17.2, 23.8, 270),
    "C22": (20.3, 29.6, 270),
    "C23": (19.8, 23.8, 270),
    "C24": (18.65, 26.6, 90),
    "C25": (18.5, 23.8, 270),
    "FB1": (18.0, 29.6, 0),
    "Y2": (22.95, 24.78, 180),
    "C26": (20.25, 27.7, 270),
    "R22": (20.25, 25.8, 270),
}

# Silkscreen notes beside the connectors (local mm, text, rotation).
SILK = [
    ((43.0, 2.5), "J1: 9V+ GND", 0),
    ((2.8, 14.05), "J2: GND BR AUX GND", 0),
    ((48.3, 30.8), "COIL", 0),
    ((52.4, 18.5), "J4", 0),
    ((14.3, 6.4), "BOOT", 0),
    ((19.1, 36.3), "RESET", 90),
    ((8.0, 38.0), "paraSustain v1.1", 0),
]

_fp_cache = {}


def mm(v):
    return pcbnew.FromMM(v)


def pt(x, y):
    return pcbnew.VECTOR2I(mm(OX + x), mm(OY + y))


# KiCad 10's library has these footprints but not their model files: without a model a part is left out of the
# 3D view and the renders.  The first two take a stock model of the same body; the other two get the models
# tools/make_3dmodels.py writes into hardware/3dmodels.
MODEL_FOR = {
    # 3.2 x 2.5 mm 4-pad ceramic package: the same body and pad layout (+-0.05 mm) as the oscillator
    "Oscillator:Oscillator_SMD_Abracon_ASE-4Pin_3.2x2.5mm":
        "${KICAD10_3DMODEL_DIR}/Crystal.3dshapes/Crystal_SMD_3225-4Pin_3.2x2.5mm.step",
    # 3 x 3 mm 16-pin TQFN: only the exposed pad underneath differs (1.6 against 1.23 mm)
    "Package_DFN_QFN:TQFN-16-1EP_3x3mm_P0.5mm_EP1.23x1.23mm":
        "${KICAD10_3DMODEL_DIR}/Package_DFN_QFN.3dshapes/TQFN-16-1EP_3x3mm_P0.5mm_EP1.6x1.6mm.step",
    "Button_Switch_SMD:SW_Push_1P1T_XKB_TS-1187A": "${KIPRJMOD}/3dmodels/SW_Push_1P1T_XKB_TS-1187A.wrl",
    "Connector_USB:USB_C_Receptacle_HRO_TYPE-C-31-M-12":
        "${KIPRJMOD}/3dmodels/USB_C_Receptacle_HRO_TYPE-C-31-M-12.wrl",
}


def set_model(fp, lib_id):
    """Replace a footprint's 3D model with MODEL_FOR's, if it has an entry."""
    path = MODEL_FOR.get(lib_id)
    if path is None:
        return
    models = fp.Models()
    models.clear()
    m = pcbnew.FP_3DMODEL()
    m.m_Filename = path
    models.push_back(m)


def load_fp(lib_id):
    if lib_id not in _fp_cache:
        lib, name = lib_id.split(":", 1)
        fp = pcbnew.FootprintLoad(os.path.join(FP_DIR, lib + ".pretty"), name)
        if fp is None:
            raise RuntimeError("footprint not found: " + lib_id)
        _fp_cache[lib_id] = fp
    return pcbnew.Cast_to_FOOTPRINT(_fp_cache[lib_id].Duplicate(False))


def pad_numbers(lib_id):
    return {p.GetNumber() for p in load_fp(lib_id).Pads()}


def missing_pads_for(pins_by_ref, fp_by_ref):
    """Pins (as "REF.PIN") whose number has no pad in the ref's footprint."""
    out = []
    for ref, pins in pins_by_ref.items():
        pads = pad_numbers(fp_by_ref[ref])
        out += ["%s.%s" % (ref, p) for p in pins if p not in pads]
    return sorted(out)


def schematic_pins(sch):
    pins = {}
    for members in kicadcli.netlist(sch).values():
        for m in members:
            ref, pin = m.split(".", 1)
            pins.setdefault(ref, set()).add(pin)
    return pins


def missing_pads(sch):
    comps = kicadcli.netlist_components(sch)
    pins = schematic_pins(sch)
    return missing_pads_for(pins, {r: comps[r]["footprint"] for r in pins})


def pcb_net_name(name):
    """kicad-cli netlists print '/' inside a net name literally; the board stores it escaped."""
    return name if name.startswith("/") else name.replace("/", "{slash}")


def role_nets(nets):
    """{role: net name} from ROLE_PIN."""
    where = {m: n for n, ms in nets.items() for m in ms}
    return {role: where[pin] for role, pin in ROLE_PIN.items()}


def courtyard_box(fp):
    """Bounding box (x0, y0, x1, y1) in board mm of the footprint's front courtyard."""
    box = None
    for it in fp.GraphicalItems():
        if it.GetLayer() != pcbnew.F_CrtYd:
            continue
        bb = it.GetBoundingBox()
        b = (pcbnew.ToMM(bb.GetLeft()), pcbnew.ToMM(bb.GetTop()), pcbnew.ToMM(bb.GetRight()),
             pcbnew.ToMM(bb.GetBottom()))
        box = b if box is None else (min(box[0], b[0]), min(box[1], b[1]), max(box[2], b[2]), max(box[3], b[3]))
    return box


def overlaps(board):
    """Courtyard bounding-box overlaps and parts outside the outline, as readable strings."""
    boxes = {fp.GetReference(): courtyard_box(fp) for fp in board.GetFootprints()}
    out = []
    refs = sorted(boxes)
    for i, a in enumerate(refs):
        ba = boxes[a]
        if ba[0] < OX - 0.6 or ba[1] < OY - 0.6 or ba[2] > OX + W + 0.6 or ba[3] > OY + H:
            out.append("%s outside board (%.2f %.2f %.2f %.2f)" % (a, ba[0] - OX, ba[1] - OY, ba[2] - OX, ba[3] - OY))
        for b in refs[i + 1:]:
            bb = boxes[b]
            dx = min(ba[2], bb[2]) - max(ba[0], bb[0])
            dy = min(ba[3], bb[3]) - max(ba[1], bb[1])
            if dx > 0.001 and dy > 0.001:
                out.append("%s/%s overlap %.2f x %.2f" % (a, b, dx, dy))
    return out


def add_outline(board):
    r = CORNER_R
    segs = [((r, 0), (W - r, 0)), ((W, r), (W, H - r)), ((W - r, H), (r, H)), ((0, H - r), (0, r))]
    for a, b in segs:
        s = pcbnew.PCB_SHAPE(board)
        s.SetShape(pcbnew.SHAPE_T_SEGMENT)
        s.SetStart(pt(*a))
        s.SetEnd(pt(*b))
        s.SetLayer(pcbnew.Edge_Cuts)
        s.SetWidth(mm(0.1))
        board.Add(s)
    k = r * (1 - 0.5 ** 0.5)
    for a, m, b in (((0, r), (k, k), (r, 0)), ((W - r, 0), (W - k, k), (W, r)),
                    ((W, H - r), (W - k, H - k), (W - r, H)), ((r, H), (k, H - k), (0, H - r))):
        s = pcbnew.PCB_SHAPE(board)
        s.SetShape(pcbnew.SHAPE_T_ARC)
        s.SetArcGeometry(pt(*a), pt(*m), pt(*b))
        s.SetLayer(pcbnew.Edge_Cuts)
        s.SetWidth(mm(0.1))
        board.Add(s)


def add_zone(board, layer, net, priority=0, outline=None):
    z = pcbnew.ZONE(board)
    z.SetLayer(layer)
    z.SetNet(net)
    z.SetAssignedPriority(priority)
    z.SetLocalClearance(mm(0.25))
    z.SetMinThickness(mm(0.2))
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
    z.SetThermalReliefGap(mm(0.3))
    z.SetThermalReliefSpokeWidth(mm(0.3))
    z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
    pts = outline or [(0.2, 0.2), (W - 0.2, 0.2), (W - 0.2, H - 0.2), (0.2, H - 0.2)]
    poly = z.Outline()
    poly.NewOutline()
    for x, y in pts:
        poly.Append(mm(OX + x), mm(OY + y))
    board.Add(z)
    return z


def add_keepout(board, layer, pts, name):
    """No tracks, vias or pour on `layer` inside pts (local mm); pads and footprints stay allowed."""
    z = pcbnew.ZONE(board)
    z.SetIsRuleArea(True)
    z.SetZoneName(name)
    z.SetLayer(layer)
    z.SetDoNotAllowTracks(True)
    z.SetDoNotAllowVias(True)
    z.SetDoNotAllowZoneFills(True)
    z.SetDoNotAllowPads(False)
    z.SetDoNotAllowFootprints(False)
    poly = z.Outline()
    poly.NewOutline()
    for x, y in pts:
        poly.Append(mm(OX + x), mm(OY + y))
    board.Add(z)
    return z


def usb_shell_keepout():
    """F.Cu under the USB-C receptacle's metal shell (it sits on the solder mask): between the shell tabs,
    from the board edge up to just short of the signal pad row."""
    jx, jy = PLACEMENT["J6"][:2]
    return [(jx - 3.7, 0.0), (jx + 3.7, 0.0), (jx + 3.7, jy + 3.2), (jx - 3.7, jy + 3.2)]


# Mounting: four M3 holes (3.2 mm, non-plated, tied to no net), 3.5 mm in from each corner, for M3 or #4 wood
# screws into the cavity floor.  The board needs standoffs of 5 mm or more: J1-J4's through-hole pins stick out
# underneath.  Each hole gets a copper-free ring on every layer for the screw head or the standoff.
HOLE_LIB = "MountingHole:MountingHole_3.2mm_M3"
HOLE_INSET = 3.5
HOLE_KEEPOUT_R = 3.3


def mounting_holes():
    return [(HOLE_INSET, HOLE_INSET), (W - HOLE_INSET, HOLE_INSET), (HOLE_INSET, H - HOLE_INSET),
            (W - HOLE_INSET, H - HOLE_INSET)]


def add_mounting_holes(board):
    lib, name = HOLE_LIB.split(":")
    for i, (x, y) in enumerate(mounting_holes(), 1):
        fp = load_fp(HOLE_LIB)
        fp.SetFPID(pcbnew.LIB_ID(lib, name))
        fp.SetReference("H%d" % i)
        fp.SetValue("M3")
        fp.Reference().SetVisible(False)
        fp.Value().SetVisible(False)
        fp.SetBoardOnly(True)               # mechanical: no schematic symbol, nothing to assemble
        fp.SetExcludedFromBOM(True)
        fp.SetExcludedFromPosFiles(True)
        board.Add(fp)
        fp.SetPosition(pt(x, y))
        ring = [(x + HOLE_KEEPOUT_R * math.cos(math.pi * k / 12), y + HOLE_KEEPOUT_R * math.sin(math.pi * k / 12))
                for k in range(24)]
        for layer in (pcbnew.F_Cu, pcbnew.In1_Cu, pcbnew.In2_Cu, pcbnew.B_Cu):
            add_keepout(board, layer, ring, "H%d" % i)


def add_silk(board, at, text, rot=0, size=0.8):
    t = pcbnew.PCB_TEXT(board)
    t.SetText(text)
    t.SetPosition(pt(*at))
    t.SetLayer(pcbnew.F_SilkS)
    t.SetTextSize(pcbnew.VECTOR2I(mm(size), mm(size)))
    t.SetTextThickness(mm(0.12))
    t.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_LEFT)
    t.SetTextAngle(pcbnew.EDA_ANGLE(rot, pcbnew.DEGREES_T))
    board.Add(t)


def write_project(roles, path=PRO):
    power = sorted(roles[r] for r in POWER_ROLES if r in roles)
    pro = {
        "board": {"design_settings": {
            "defaults": {"board_outline_line_width": 0.1, "copper_line_width": 0.2, "silk_line_width": 0.12,
                         "silk_text_size_h": 0.8, "silk_text_size_v": 0.8, "silk_text_thickness": 0.12},
            "rules": {"min_clearance": RULES["min_clearance"], "min_track_width": RULES["min_track"],
                      "min_copper_edge_clearance": RULES["edge_clearance"], "min_via_diameter": 0.5,
                      "min_via_annular_width": 0.1, "min_through_hole_diameter": 0.3, "min_hole_to_hole": 0.25,
                      "min_hole_clearance": 0.2, "min_connection": 0.0, "min_silk_clearance": 0.0,
                      "min_text_height": 0.6, "min_text_thickness": 0.1, "solder_mask_to_copper_clearance": 0.0,
                      "max_error": 0.005},
            "rule_severities": {"silk_over_copper": "ignore", "silk_overlap": "ignore",
                                "silk_edge_clearance": "ignore", "lib_footprint_mismatch": "ignore",
                                "lib_footprint_issues": "ignore", "text_height": "ignore",
                                "text_thickness": "ignore"},
            "track_widths": [0.0, 0.2, 0.3, 0.4, 0.6],
            "via_dimensions": [{"diameter": 0.0, "drill": 0.0}, {"diameter": 0.6, "drill": 0.3}],
        }},
        "meta": {"filename": os.path.basename(path), "version": 3},
        "net_settings": {
            "classes": [
                {"name": "Default", "clearance": RULES["clearance"], "track_width": RULES["track"],
                 "via_diameter": RULES["via_d"], "via_drill": RULES["via_drill"], "microvia_diameter": 0.3,
                 "microvia_drill": 0.1, "diff_pair_width": 0.2, "diff_pair_gap": 0.25, "diff_pair_via_gap": 0.25,
                 "bus_width": 12, "wire_width": 6, "line_style": 0, "priority": 2147483647,
                 "pcb_color": "rgba(0, 0, 0, 0.000)", "schematic_color": "rgba(0, 0, 0, 0.000)"},
                {"name": "Power", "clearance": RULES["clearance"], "track_width": RULES["power_track"],
                 "via_diameter": RULES["via_d"], "via_drill": RULES["via_drill"], "microvia_diameter": 0.3,
                 "microvia_drill": 0.1, "diff_pair_width": 0.2, "diff_pair_gap": 0.25, "diff_pair_via_gap": 0.25,
                 "bus_width": 12, "wire_width": 6, "line_style": 0, "priority": 0,
                 "pcb_color": "rgba(0, 0, 0, 0.000)", "schematic_color": "rgba(0, 0, 0, 0.000)"},
            ],
            "meta": {"version": 5},
            "netclass_patterns": [{"netclass": "Power", "pattern": n} for n in power],
        },
        "sheets": [],
        "boards": [],
        "text_variables": {},
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(pro, f, indent=2)


def build(route=True, out=PCB):
    """Build the board; save it (and its .kicad_pro) to `out` unless out is None."""
    nets = kicadcli.netlist(SCH)
    comps = kicadcli.netlist_components(SCH)
    roles = role_nets(nets)
    missing = missing_pads_for(schematic_pins(SCH), {r: comps[r]["footprint"] for r in comps})
    if missing:
        raise SystemExit("schematic pins without a footprint pad: %s" % missing)
    unplaced = sorted(set(comps) - set(PLACEMENT))
    if unplaced:
        raise SystemExit("no placement for: %s" % unplaced)

    board = pcbnew.BOARD()
    board.SetCopperLayerCount(4)
    board.SetLayerName(pcbnew.In1_Cu, "In1.Cu")
    board.SetLayerType(pcbnew.In1_Cu, pcbnew.LT_POWER)
    board.SetLayerType(pcbnew.In2_Cu, pcbnew.LT_POWER)
    ds = board.GetDesignSettings()
    ds.SetBoardThickness(mm(1.6))

    netinfo = {}
    for name in sorted(nets):
        ni = pcbnew.NETINFO_ITEM(board, pcb_net_name(name))
        board.Add(ni)
        netinfo[name] = ni
    pin_net = {m: n for n, ms in nets.items() for m in ms}

    for ref in sorted(comps):
        c = comps[ref]
        lib, name = c["footprint"].split(":", 1)
        fp = load_fp(c["footprint"])
        set_model(fp, c["footprint"])
        fp.SetFPID(pcbnew.LIB_ID(lib, name))
        fp.SetReference(ref)
        fp.SetValue(c["value"])
        fp.Reference().SetVisible(False)
        for k, v in c["fields"].items():
            if k not in ("Reference", "Value", "Footprint") and v:
                fp.SetField(k, v)
                fp.GetField(k).SetVisible(False)
        fp.Value().SetVisible(False)
        if c.get("uuid"):
            fp.SetPath(pcbnew.KIID_PATH("/" + c["uuid"]))
            fp.SetSheetname("Root")
            fp.SetSheetfile("paraSustain.kicad_sch")
        if c.get("dnp"):
            fp.SetDNP(True)
            fp.SetExcludedFromBOM(True)
            fp.SetExcludedFromPosFiles(True)
        x, y, rot = PLACEMENT[ref]
        board.Add(fp)
        fp.SetPosition(pt(x, y))
        fp.SetOrientationDegrees(rot)
        for pad in fp.Pads():
            n = pin_net.get("%s.%s" % (ref, pad.GetNumber()))
            if n is not None:
                pad.SetNet(netinfo[n])

    add_outline(board)
    for at, text, rot in SILK:
        add_silk(board, at, text, rot)
    add_zone(board, pcbnew.In1_Cu, netinfo[roles["GND"]])
    add_zone(board, pcbnew.In2_Cu, netinfo[roles["V3V3"]])
    add_keepout(board, pcbnew.F_Cu, usb_shell_keepout(), "J6 shell")
    add_mounting_holes(board)

    if route:
        import pcbroute
        pcbroute.route_board(board, roles)

    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    if out:
        pcbnew.SaveBoard(out, board)
        write_project(roles, out[:-len(".kicad_pcb")] + ".kicad_pro")
    return board


if __name__ == "__main__":
    b = build(route="--no-route" not in sys.argv)
    probs = overlaps(b)
    print("\n".join(probs) if probs else "no courtyard overlaps")
    print("saved", PCB)
