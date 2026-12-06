"""Tests for the PCB build. Run with KiCad's python:
   "C:\\Program Files\\KiCad\\10.0\\bin\\python.exe" tools/test_pcb.py
"""
import hashlib
import math
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_pcb  # noqa: E402
import pcbnew  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCH = os.path.join(ROOT, "hardware", "paraSustain.kicad_sch")


def test_missing_pad_is_reported():
    # a 4-pin symbol on a 3-pad footprint must name the orphan pin
    got = build_pcb.missing_pads_for({"D9": {"1", "2", "3", "4"}}, {"D9": "Package_TO_SOT_SMD:SOT-23"})
    assert got == ["D9.4"], got


def test_all_pins_have_pads():
    missing = build_pcb.missing_pads(SCH)
    assert not missing, "schematic pins without a footprint pad: %s" % missing


def test_adc_is_strapped_for_i2s_master_at_256fs_with_its_analog_side_on_5v():
    # PCM1808: MD1 = MD0 = high -> master, SCKI = 256 fs (12.288 MHz -> 48 kHz); FMT low -> I2S. Its VCC (analog)
    # is a 4.5-5.5 V pin: it comes from the 5 V buck through FB1, the 3.3 V rail only feeds VDD.
    import kicadcli
    nets = kicadcli.netlist(SCH)
    where = {m: n for n, ms in nets.items() for m in ms}
    v3, gnd, v5 = where["U2.5"], where["J1.2"], where["L1.2"]
    assert where["U4.10"] == where["U4.11"] == where["U4.4"] == v3
    assert where["U4.12"] == where["U4.2"] == where["U4.5"] == gnd
    assert {"FB1.1", "FB1.2"} & nets[v5] and {"FB1.1", "FB1.2"} & nets[where["U4.3"]]
    assert where["U4.3"] not in (v3, v5)
    # I2S on GPIO2-4 as before (DOUT, BCK, LRCK), master clock from the oscillator through R22
    assert (where["U4.9"], where["U4.8"], where["U4.7"]) == (where["U6.4"], where["U6.5"], where["U6.6"])
    assert where["U4.6"] == where["R22.1"]
    assert kicadcli.netlist_components(SCH)["U4"]["fields"].get("MPN") == "PCM1808PWR"


_board = []


def board():
    if not _board:
        _board.append(build_pcb.build(route=False, out=None))
    return _board[0]


def _digest(path):
    if not os.path.exists(path):
        return None
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def test_test_build_leaves_the_board_files_alone():
    # an unrouted build for the tests must not overwrite the routed board (or its project) on disk
    before = [_digest(p) for p in (build_pcb.PCB, build_pcb.PRO)]
    build_pcb.build(route=False, out=None)
    assert [_digest(p) for p in (build_pcb.PCB, build_pcb.PRO)] == before


def _off_45(x1, y1, x2, y2):
    """Degrees between a segment and the nearest multiple of 45 (0 for a point)."""
    if (x1, y1) == (x2, y2):
        return 0.0
    a = math.degrees(math.atan2(y2 - y1, x2 - x1)) % 45.0
    return min(a, 45.0 - a)


def test_usb_hand_route_runs_at_0_45_or_90_degrees():
    import kicadcli
    import pcbroute
    fps = {fp.GetReference(): fp for fp in board().GetFootprints()}
    roles = build_pcb.role_nets(kicadcli.netlist(SCH))
    bad = [(net, it) for net, items, _pads in pcbroute.usb_pair(fps, roles) for it in items
           if it[0] == "seg" and _off_45(*it[2:6]) > 0.05]
    assert not bad, bad


def test_routed_board_tracks_run_at_0_45_or_90_degrees():
    b = pcbnew.LoadBoard(build_pcb.PCB)
    bad = []
    for t in b.GetTracks():
        if t.GetClass() == "PCB_TRACK":
            s, e = t.GetStart(), t.GetEnd()
            off = _off_45(s.x, s.y, e.x, e.y)
            if off > 0.05:
                bad.append((t.GetNetname(), t.GetLayerName(), round(off, 1)))
    assert not bad, "%d off-angle tracks, e.g. %s" % (len(bad), bad[:5])


def test_routed_board_is_complete_and_drc_clean():
    # the board that goes to the fab: every net joined, no rule errors, and it still matches the schematic
    import kicadcli
    rep = kicadcli.drc(build_pcb.PCB, refill=True, parity=True)
    errors = [(v["type"], v["description"]) for v in rep.get("violations", []) if v["severity"] == "error"]
    unconnected = [v["description"] for v in rep.get("unconnected_items", [])]
    parity = [v["description"] for v in rep.get("schematic_parity", [])]
    assert not errors and not unconnected and not parity, (errors[:5], unconnected[:5], parity[:5])


def model_file(path):
    """A footprint's 3D model path with KiCad's path variables filled in."""
    share3d = os.path.join(os.path.dirname(os.path.dirname(pcbnew.__file__)), "..", "..", "share", "kicad",
                           "3dmodels")
    for var in ("${KICAD10_3DMODEL_DIR}", "${KICAD9_3DMODEL_DIR}", "${KICAD8_3DMODEL_DIR}"):
        path = path.replace(var, share3d)
    return os.path.normpath(path.replace("${KIPRJMOD}", os.path.dirname(build_pcb.PCB)))


def test_every_part_has_a_3d_model_file():
    # a footprint whose model file is missing is simply left out of the 3D view and the renders
    missing = []
    for fp in board().GetFootprints():
        if fp.IsBoardOnly():                # mounting holes: nothing to show
            continue
        files = [model_file(m.m_Filename) for m in fp.Models() if m.m_Show]
        if not files or not all(os.path.isfile(f) for f in files):
            missing.append((fp.GetReference(), [m.m_Filename for m in fp.Models()]))
    assert not missing, missing


def test_generated_3d_models_fill_their_footprints():
    # VRML is in 0.1 inch: a units slip makes a model 2.54 times too big (past the courtyard) or too small
    import re
    for lib_id, path in build_pcb.MODEL_FOR.items():
        if "${KIPRJMOD}" not in path:
            continue
        with open(model_file(path), encoding="utf-8") as f:
            pts = [tuple(float(v) * 2.54 for v in p.split()) for blk in re.findall(r"point \[([^\]]*)\]", f.read())
                   for p in blk.split(",")]
        xs, ys = [p[0] for p in pts], [-p[1] for p in pts]
        fp = build_pcb.load_fp(lib_id)
        bb = None
        for g in fp.GraphicalItems():
            if g.GetLayer() == pcbnew.F_CrtYd:
                if bb is None:
                    bb = g.GetBoundingBox()
                else:
                    bb.Merge(g.GetBoundingBox())    # in place: its return value refers into bb
        x0, x1, y0, y1 = (pcbnew.ToMM(v) for v in (bb.GetLeft(), bb.GetRight(), bb.GetTop(), bb.GetBottom()))
        assert x0 <= min(xs) and max(xs) <= x1 and y0 <= min(ys) and max(ys) <= y1, (lib_id, (x0, x1, y0, y1))
        assert max(xs) - min(xs) > 0.7 * (x1 - x0), (lib_id, max(xs) - min(xs), x1 - x0)


EDGE_MM = 2.0
EDGE_EXEMPT = {"J6"}        # top-mount USB-C: a plug only fits with the socket flush with the edge (user's call)


def test_parts_keep_2mm_from_the_board_edge():
    near = []
    for fp in board().GetFootprints():
        ref = fp.GetReference()
        if ref in EDGE_EXEMPT or fp.IsBoardOnly():
            continue
        bb = fp.GetCourtyard(pcbnew.F_CrtYd).BBox()
        x0, x1, y0, y1 = (pcbnew.ToMM(v) for v in (bb.GetLeft(), bb.GetRight(), bb.GetTop(), bb.GetBottom()))
        gap = min(x0 - build_pcb.OX, build_pcb.OX + build_pcb.W - x1, y0 - build_pcb.OY,
                  build_pcb.OY + build_pcb.H - y1)
        if gap < EDGE_MM:
            near.append((ref, round(gap, 2)))
    assert not near, near


def test_usb_c_socket_stays_flush_with_the_edge():
    bb = [fp for fp in board().GetFootprints() if fp.GetReference() == "J6"][0].GetBoundingBox(False)
    assert pcbnew.ToMM(bb.GetTop()) <= build_pcb.OY + 0.01, pcbnew.ToMM(bb.GetTop()) - build_pcb.OY


def test_four_m3_mounting_holes_one_near_each_corner():
    holes = [fp for fp in board().GetFootprints() if "MountingHole_3.2mm_M3" in fp.GetFPIDAsString()]
    assert len(holes) == 4, [h.GetReference() for h in holes]
    corners = {(build_pcb.OX + cx, build_pcb.OY + cy) for cx in (0, build_pcb.W) for cy in (0, build_pcb.H)}
    for h in holes:
        x, y = pcbnew.ToMM(h.GetPosition().x), pcbnew.ToMM(h.GetPosition().y)
        c = min(corners, key=lambda c: math.hypot(c[0] - x, c[1] - y))
        assert abs(c[0] - x) <= 4.0 and abs(c[1] - y) <= 4.0, (h.GetReference(), x, y)
        corners.discard(c)
        # mechanical only: no schematic symbol, nothing for the assembler
        assert h.IsBoardOnly() and h.IsExcludedFromBOM() and h.IsExcludedFromPosFiles(), h.GetReference()
    assert not corners


def test_no_courtyard_overlaps():
    probs = build_pcb.overlaps(board())
    assert not probs, probs


def test_silk_labels_clear_every_courtyard():
    # a board label under a part body is unreadable once assembled (and gets clipped off its pads)
    b = board()
    boxes = {fp.GetReference(): build_pcb.courtyard_box(fp) for fp in b.GetFootprints()}
    hits = []
    for t in b.GetDrawings():
        if t.GetClass() != "PCB_TEXT" or t.GetLayer() != pcbnew.F_SilkS:
            continue
        bb = t.GetBoundingBox()
        tx0, ty0, tx1, ty1 = (pcbnew.ToMM(v) for v in (bb.GetLeft(), bb.GetTop(), bb.GetRight(), bb.GetBottom()))
        for ref, box in boxes.items():
            if box is None:
                continue
            x0, y0, x1, y1 = box
            if tx0 < x1 and x0 < tx1 and ty0 < y1 and y0 < ty1:
                hits.append("%r on %s" % (t.GetText(), ref))
    assert not hits, hits


# cap -> (IC, supply pin it decouples)
DECOUPLING = {"C40": ("U6", "1"), "C52": ("U6", "1"), "C41": ("U6", "10"), "C42": ("U6", "22"),
              "C48": ("U6", "23"), "C43": ("U6", "33"), "C44": ("U6", "42"), "C51": ("U6", "43"),
              "C50": ("U6", "44"), "C47": ("U6", "45"), "C45": ("U6", "49"), "C49": ("U6", "50"),
              "C55": ("U7", "8"), "C21": ("U4", "1"), "C23": ("U4", "4"), "C25": ("U4", "3"),
              "C17": ("U3", "8"), "C31": ("U5", "7"), "C2": ("U1", "3"), "C6": ("U2", "1"), "C7": ("U2", "5"),
              "C26": ("Y2", "4")}
MAX_DECOUPLING_MM = 4.5


def test_decoupling_caps_sit_near_their_pins():
    fps = {fp.GetReference(): fp for fp in board().GetFootprints()}
    far = []
    for cap, (ic, pin) in DECOUPLING.items():
        ip = fps[ic].FindPadByNumber(pin)
        cp = [p for p in fps[cap].Pads() if p.GetNetname() == ip.GetNetname()]
        assert cp, "%s shares no net with %s.%s" % (cap, ic, pin)
        d = (cp[0].GetPosition() - ip.GetPosition()).EuclideanNorm() / 1e6
        if d > MAX_DECOUPLING_MM:
            far.append("%s->%s.%s %.2f mm" % (cap, ic, pin, d))
    assert not far, far


if __name__ == "__main__":
    fails = 0
    only = sys.argv[1:]
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn) and (not only or name in only):
            try:
                fn()
                print("PASS", name)
            except Exception:
                fails += 1
                print("FAIL", name)
                traceback.print_exc()
    print("%d failed" % fails)
    sys.exit(1 if fails else 0)
