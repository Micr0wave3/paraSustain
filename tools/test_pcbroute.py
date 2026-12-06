"""Tests for the grid router on small synthetic boards. Run with KiCad's python:
   "C:\Program Files\KiCad\10.0\bin\python.exe" tools/test_pcbroute.py
"""
import math
import os
import sys
import tempfile
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pcbnew  # noqa: E402
import build_pcb  # noqa: E402
import kicadcli  # noqa: E402
import pcbroute  # noqa: E402

OUT = os.path.join(tempfile.gettempdir(), "pcbroute_test")
os.makedirs(OUT, exist_ok=True)
R0402 = "Resistor_SMD:R_0402_1005Metric"


def mm(v):
    return pcbnew.FromMM(v)


def make_board(w, h, parts, nets):
    """parts: {ref: (lib_id, x, y, rot)}; nets: {name: ["REF.PAD", ...]}."""
    b = pcbnew.BOARD()
    b.SetCopperLayerCount(4)
    for (x0, y0), (x1, y1) in (((0, 0), (w, 0)), ((w, 0), (w, h)), ((w, h), (0, h)), ((0, h), (0, 0))):
        s = pcbnew.PCB_SHAPE(b)
        s.SetShape(pcbnew.SHAPE_T_SEGMENT)
        s.SetStart(pcbnew.VECTOR2I(mm(x0), mm(y0)))
        s.SetEnd(pcbnew.VECTOR2I(mm(x1), mm(y1)))
        s.SetLayer(pcbnew.Edge_Cuts)
        b.Add(s)
    ni = {}
    for n in nets:
        ni[n] = pcbnew.NETINFO_ITEM(b, n)
        b.Add(ni[n])
    where = {m: n for n, ms in nets.items() for m in ms}
    for ref, (lib, x, y, rot) in parts.items():
        fp = build_pcb.load_fp(lib)
        fp.SetReference(ref)
        b.Add(fp)
        fp.SetPosition(pcbnew.VECTOR2I(mm(x), mm(y)))
        fp.SetOrientationDegrees(rot)
        for pad in fp.Pads():
            n = where.get("%s.%s" % (ref, pad.GetNumber()))
            if n:
                pad.SetNet(ni[n])
    return b, ni


def drc_clean(b, name, zones=()):
    path = os.path.join(OUT, name + ".kicad_pcb")
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
    pcbnew.SaveBoard(path, b)
    build_pcb.write_project({}, path[:-len(".kicad_pcb")] + ".kicad_pro")
    rep = kicadcli.drc(path, refill=True, parity=False)
    bad = [v for v in rep.get("violations", []) if v["severity"] == "error"]
    unc = rep.get("unconnected_items", [])
    assert not bad, [(v["type"], v["description"]) for v in bad]
    assert not unc, "%d unconnected: %s" % (len(unc), [v["description"] for v in unc][:5])


def off_angle(board, tol_deg=0.05):
    """(net, layer, degrees off the nearest multiple of 45) for every track that is not at 0/45/90/135."""
    bad = []
    for t in board.GetTracks():
        if t.GetClass() != "PCB_TRACK":
            continue
        dx, dy = t.GetEnd().x - t.GetStart().x, t.GetEnd().y - t.GetStart().y
        if dx == 0 and dy == 0:
            continue
        a = math.degrees(math.atan2(dy, dx)) % 45.0
        if min(a, 45.0 - a) > tol_deg:
            bad.append((t.GetNetname(), t.GetLayerName(), round(min(a, 45.0 - a), 2)))
    return bad


def test_every_routed_track_runs_at_0_45_or_90_degrees():
    # the pads are offset 10 mm in x and 3 mm in y: a straight shortcut between them would run at about 17 deg
    b, _ = make_board(20, 12, {"R1": (R0402, 5, 4, 0), "R2": (R0402, 15, 7, 0), "R3": (R0402, 10, 9, 90)},
                      {"A": ["R1.2", "R2.1"], "B": ["R1.1", "R3.1"], "C": ["R2.2", "R3.2"]})
    rep = pcbroute.route(b, ["A", "B", "C"], plane_nets={})
    assert not rep["failed"], rep
    bad = off_angle(b)
    assert not bad, bad
    drc_clean(b, "octilinear")


def test_two_crossing_nets_route_drc_clean():
    # A runs straight between the parts; B must get round it (other side or the back layer)
    b, _ = make_board(20, 12, {"R1": (R0402, 5, 6, 0), "R2": (R0402, 15, 6, 0)},
                      {"A": ["R1.2", "R2.1"], "B": ["R1.1", "R2.2"]})
    rep = pcbroute.route(b, ["A", "B"], plane_nets={})
    assert not rep["failed"], rep
    drc_clean(b, "crossing")


def test_plane_pads_get_a_via_to_their_plane():
    b, ni = make_board(20, 12, {"R1": (R0402, 6, 6, 0), "R2": (R0402, 14, 6, 90)},
                       {"GND": ["R1.1", "R2.1"], "A": ["R1.2", "R2.2"]})
    z = pcbnew.ZONE(b)
    z.SetLayer(pcbnew.In1_Cu)
    z.SetNet(ni["GND"])
    z.SetLocalClearance(mm(0.25))
    o = z.Outline()
    o.NewOutline()
    for x, y in ((0.3, 0.3), (19.7, 0.3), (19.7, 11.7), (0.3, 11.7)):
        o.Append(mm(x), mm(y))
    b.Add(z)
    rep = pcbroute.route(b, ["A"], plane_nets={"GND": pcbnew.In1_Cu})
    assert not rep["failed"], rep
    assert sum(1 for t in b.GetTracks() if t.GetClass() == "PCB_VIA" and t.GetNetname() == "GND") >= 2
    drc_clean(b, "plane")


def test_ripping_a_fanout_also_rips_the_fanouts_that_hang_off_it():
    # Two neighbouring plane pins: the second fan-out ends on the first one's copper instead of a via of its own.
    # If the first is later ripped up for another net, the second has to go with it.  Left alone it re-fans onto
    # the second's stub and the pair ends up joined to each other and to nothing else (RP2040 pins 48/49 once).
    qfn = "Package_DFN_QFN:QFN-56-1EP_7x7mm_P0.4mm_EP3.2x3.2mm"
    b, ni = make_board(30, 24, {"U1": (qfn, 15, 12, 0)}, {"P": ["U1.4", "U1.5"]})
    r = pcbroute.Router(b, grid=0.05, log=lambda *a: None)
    net = ni["P"].GetNetCode()
    first, second = sorted(r.net_pads[net])
    tasks = [("fan:" + pk, "fan", pk, net, ()) for pk in (first, second)]
    assert not r.run(tasks)
    own_vias = {k: [it for it in r.tasks[k]["items"] if it[0] == "via"] for k in ("fan:" + first, "fan:" + second)}
    assert own_vias["fan:" + first] and not own_vias["fan:" + second], ("setup: second should hang off first",
                                                                       own_vias)
    gone = r.rip_with_dependents({"fan:" + first})
    assert gone == {"fan:" + first, "fan:" + second}, gone
    assert not r.tasks, list(r.tasks)


def test_fine_pitch_neighbours_escape():
    # two adjacent 0.4 mm-pitch QFN pins on different nets, each to its own resistor
    qfn = "Package_DFN_QFN:QFN-56-1EP_7x7mm_P0.4mm_EP3.2x3.2mm"
    b, _ = make_board(30, 24, {"U1": (qfn, 15, 12, 0), "R1": (R0402, 6, 9, 0), "R2": (R0402, 6, 15, 0)},
                      {"A": ["U1.4", "R1.2"], "B": ["U1.5", "R2.2"], "C": ["U1.6", "R1.1"]})
    rep = pcbroute.route(b, ["A", "B", "C"], plane_nets={})
    assert not rep["failed"], rep
    drc_clean(b, "finepitch")


def test_fixed_copper_is_kept_and_routed_around():
    # A is hand-routed straight across; the router must leave it exactly as given and take B round it
    b, _ = make_board(20, 12, {"R1": (R0402, 5, 6, 0), "R2": (R0402, 15, 6, 0)},
                      {"A": ["R1.2", "R2.1"], "B": ["R1.1", "R2.2"]})
    fps = {fp.GetReference(): fp for fp in b.GetFootprints()}
    a1 = fps["R1"].FindPadByNumber("2").GetPosition()
    a2 = fps["R2"].FindPadByNumber("1").GetPosition()
    x1, y1, x2, y2 = (pcbnew.ToMM(v) for v in (a1.x, a1.y, a2.x, a2.y))
    rep = pcbroute.route(b, ["B"], plane_nets={}, fixed=[("A", [("seg", 0, x1, y1, x2, y2, 0.2)], ["R1.2", "R2.1"])])
    assert not rep["failed"], rep
    a_tracks = [(round(pcbnew.ToMM(t.GetStart().x), 3), round(pcbnew.ToMM(t.GetEnd().x), 3))
                for t in b.GetTracks() if t.GetNetname() == "A"]
    assert a_tracks == [(round(x1, 3), round(x2, 3))], a_tracks
    drc_clean(b, "fixed")


def test_pads_joined_by_fixed_copper_count_as_connected():
    # R1.2-R2.1 are hand-joined; routing net A must add only the branch to R3, not a second R1-R2 track
    b, _ = make_board(20, 14, {"R1": (R0402, 5, 6, 0), "R2": (R0402, 10, 6, 0), "R3": (R0402, 10, 10, 90)},
                      {"A": ["R1.2", "R2.1", "R3.1"]})
    fps = {fp.GetReference(): fp for fp in b.GetFootprints()}
    p1 = fps["R1"].FindPadByNumber("2").GetPosition()
    p2 = fps["R2"].FindPadByNumber("1").GetPosition()
    x1, y1, x2, y2 = (pcbnew.ToMM(v) for v in (p1.x, p1.y, p2.x, p2.y))
    rep = pcbroute.route(b, ["A"], plane_nets={}, fixed=[("A", [("seg", 0, x1, y1, x2, y2, 0.2)], ["R1.2", "R2.1"])])
    assert not rep["failed"], rep
    added = sum(math.hypot(it[4] - it[2], it[5] - it[3]) for t in rep["router"].tasks.values()
                for it in t["items"] if it[0] == "seg")
    assert added < 5.0, "router added %.2f mm (R2 to R3 is about 3.5 mm)" % added
    drc_clean(b, "fixedjoin")


def test_keepout_area_is_avoided():
    # a no-tracks/no-vias rule area on F.Cu sits right on the straight line between the two pads
    b, _ = make_board(20, 12, {"R1": (R0402, 5, 6, 0), "R2": (R0402, 15, 6, 0)}, {"A": ["R1.2", "R2.1"]})
    z = pcbnew.ZONE(b)
    z.SetIsRuleArea(True)
    z.SetLayer(pcbnew.F_Cu)
    z.SetDoNotAllowTracks(True)
    z.SetDoNotAllowVias(True)
    z.SetDoNotAllowZoneFills(True)
    z.SetDoNotAllowPads(False)
    z.SetDoNotAllowFootprints(False)
    o = z.Outline()
    o.NewOutline()
    for x, y in ((8, 3), (12, 3), (12, 9), (8, 9)):
        o.Append(mm(x), mm(y))
    b.Add(z)
    rep = pcbroute.route(b, ["A"], plane_nets={})
    assert not rep["failed"], rep
    drc_clean(b, "keepout")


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
