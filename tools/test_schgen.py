"""Tests for the schematic generator. Run with KiCad's python:
   "C:\\Program Files\\KiCad\\10.0\\bin\\python.exe" tools/test_schgen.py
"""
import os
import sys
import tempfile
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from schgen import Schematic  # noqa: E402
import kicadcli  # noqa: E402

OUT = os.path.join(tempfile.gettempdir(), "schgen_test")
os.makedirs(OUT, exist_ok=True)


def _check(sch, name):
    path = os.path.join(OUT, name + ".kicad_sch")
    sch.write(path)
    expected = sch.expected_nets()
    actual = kicadcli.netlist(path)
    errs = kicadcli.compare_nets(expected, actual)
    assert not errs, "\n".join(errs)
    return path


def test_rotations():
    s = Schematic(paper="A4", project="schgen_test")
    j = s.part("J1", "Connector_Generic:Conn_01x08", "CONN", at=(30.48, 50.8))
    for i, rot in enumerate([0, 90, 180, 270]):
        r = s.part("R%d" % (i + 1), "Device:R", "10k", at=(76.2 + i * 25.4, 50.8), rot=rot)
        s.net("N%da" % i, [(j, str(2 * i + 1)), (r, "1")])
        s.net("N%db" % i, [(j, str(2 * i + 2)), (r, "2")])
    _check(s, "rotations")


def test_mirror():
    s = Schematic(paper="A4", project="schgen_test")
    j = s.part("J1", "Connector_Generic:Conn_01x04", "CONN", at=(30.48, 50.8), mirror=True)
    assert j.p("1")[0] > 30.48, "mirrored connector pins must face right"
    r1 = s.part("R1", "Device:R", "1k", at=(60.96, 50.8))
    r2 = s.part("R2", "Device:R", "1k", at=(76.2, 50.8))
    s.net("A", [(j, "1"), (r1, "1")])
    s.net("B", [(j, "2"), (r1, "2")])
    s.net("C", [(j, "3"), (r2, "1")])
    s.net("D", [(j, "4"), (r2, "2")])
    _check(s, "mirror")


def test_tee_junction():
    s = Schematic(paper="A4", project="schgen_test")
    j = s.part("J1", "Connector_Generic:Conn_01x03", "CONN", at=(30.48, 50.8))
    r1 = s.part("R1", "Device:R", "1k", at=(76.2, 45.72))
    r2 = s.part("R2", "Device:R", "1k", at=(101.6, 45.72))
    s.net("COMMON", [(j, "1"), (j, "2"), (r1, "1"), (r2, "1")])
    s.net("A", [(j, "3"), (r1, "2"), (r2, "2")])
    path = _check(s, "tee")
    text = open(path, encoding="utf-8").read()
    assert "(junction" in text, "tee connection must carry a junction"


def test_no_labels_or_power_ports():
    s = Schematic(paper="A4", project="schgen_test")
    j = s.part("J1", "Connector_Generic:Conn_01x02", "CONN", at=(30.48, 50.8))
    r = s.part("R1", "Device:R", "1k", at=(76.2, 50.8))
    s.net("GND", [(j, "1"), (r, "1")])
    s.net("V", [(j, "2"), (r, "2")], flag=(50.8, 30.48))
    # a second flagged net must stay separate from V (PWR_FLAG must not act as a global label)
    r2 = s.part("R2", "Device:R", "1k", at=(101.6, 50.8))
    s.net("W", [(r2, "1"), (r2, "2")], flag=(101.6, 30.48))
    path = _check(s, "nolabels")
    text = open(path, encoding="utf-8").read()
    for bad in ("(label ", "(global_label", "(hierarchical_label", '"power:GND"', '"power:+'):
        assert bad not in text, "found forbidden item " + bad
    assert '"power:PWR_FLAG"' in text


def test_erc_clean_on_simple_circuit():
    s = Schematic(paper="A4", project="schgen_test")
    j = s.part("J1", "Connector_Generic:Conn_01x02", "CONN", at=(30.48, 50.8))
    r = s.part("R1", "Device:R", "1k", at=(76.2, 50.8))
    s.net("A", [(j, "1"), (r, "1")])
    s.net("B", [(j, "2"), (r, "2")])
    path = _check(s, "erc")
    rep = kicadcli.erc(path)
    errors = [v for v in rep if v["severity"] == "error"]
    assert not errors, errors


def test_trunk_overhang_is_trimmed():
    s = Schematic(paper="A4", project="schgen_test")
    j = s.part("J1", "Connector_Generic:Conn_01x02", "CONN", at=(30.48, 50.8))
    r = s.part("R1", "Device:R", "1k", at=(76.2, 50.8))
    s.net("A", [(j, "1"), (r, "1")])
    s.net("G", [(j, "2"), (r, "2")], trunk=[(15.24, 63.5), (127.0, 63.5)])
    path = _check(s, "overhang")
    dangling = [v for v in kicadcli.erc(path) if v["type"] == "unconnected_wire_endpoint"]
    assert not dangling, "trunk tails past the last tap must be trimmed: %d dangling" % len(dangling)


def test_derived_symbol_matches_library():
    s = Schematic(paper="A4", project="schgen_test")
    j = s.part("J1", "Connector_Generic:Conn_01x02", "CONN", at=(30.48, 50.8))
    u = s.part("U1", "Amplifier_Operational:TLV9062xD", "TLV9062", at=(76.2, 50.8), unit=3)
    s.net("VP", [(j, "1"), (u, "8")])
    s.net("VN", [(j, "2"), (u, "4")])
    path = _check(s, "derived")
    mism = [v for v in kicadcli.erc(path) if v["type"] == "lib_symbol_mismatch"]
    assert not mism, "embedded copy of a derived symbol must equal KiCad's flattened library symbol"


def test_project_library_symbol_loads():
    # parts KiCad's stock libraries lack (the PCM1808 ADC) come from hardware/paraSustain.kicad_sym
    import symlib
    sym = symlib.load("paraSustain:PCM1808")
    names = {p.number: p.name for p in sym.pins}
    assert names == {"1": "VREF", "2": "AGND", "3": "VCC", "4": "VDD", "5": "DGND", "6": "SCKI", "7": "LRCK",
                     "8": "BCK", "9": "DOUT", "10": "MD0", "11": "MD1", "12": "FMT", "13": "VINL", "14": "VINR"}, names
    assert sym.prop("Footprint") == "Package_SO:TSSOP-14_4.4x5mm_P0.65mm"


def test_horizontal_small_part_text_above_and_below():
    s = Schematic(paper="A4", project="schgen_test")
    for ref, lib, rot in (("D1", "Device:LED", 0), ("D2", "Diode:1N5819WS", 180), ("R1", "Device:R", 90)):
        p = s.part(ref, lib, "X", at=(50.8, 50.8), rot=rot)
        body = p.body_rect()
        lay = {name: pos for name, _, pos, _, _, _ in p.field_layout()}
        assert lay["Reference"][1] < body[1], "%s reference must sit above a horizontal part" % ref
        assert lay["Value"][1] > body[3], "%s value must sit below a horizontal part" % ref
    v = s.part("R2", "Device:R", "10k", at=(80.0, 50.8))
    lay = {name: pos for name, _, pos, _, _, _ in v.field_layout()}
    assert lay["Reference"][0] > v.body_rect()[2], "vertical part text stays on the right"


def test_trunk_may_cross_pin_corridor_where_pin_wire_runs_straight():
    # R1.1 faces up; its own wire runs straight up through both approach nodes.  Net B's trunk
    # crosses that wire at the second approach node: a plain crossing, no junction, no short.
    s = Schematic(paper="A4", project="schgen_test")
    r1 = s.part("R1", "Device:R", "1k", at=(76.2, 63.5))
    r4 = s.part("R4", "Device:R", "1k", at=(76.2, 40.64))
    r3 = s.part("R3", "Device:R", "1k", at=(50.8, 57.15), rot=90)
    r2 = s.part("R2", "Device:R", "1k", at=(101.6, 57.15), rot=90)
    s.net("A", [(r1, "1"), (r4, "2")], trunk=[(76.2, 59.69), (76.2, 44.45)])
    s.net("B", [(r3, "2"), (r2, "1")], trunk=[(54.61, 57.15), (97.79, 57.15)])
    s.net("C", [(r1, "2"), (r2, "2")])
    s.net("D", [(r3, "1"), (r4, "1")])
    path = _check(s, "corridor_cross")
    text = open(path, encoding="utf-8").read()
    assert "(junction (at 76.2 57.15)" not in text, "a crossing must not carry a junction"


def test_trunk_may_not_turn_inside_a_pin_corridor():
    s = Schematic(paper="A4", project="schgen_test")
    r1 = s.part("R1", "Device:R", "1k", at=(76.2, 63.5))
    r4 = s.part("R4", "Device:R", "1k", at=(76.2, 40.64))
    r3 = s.part("R3", "Device:R", "1k", at=(50.8, 57.15), rot=90)
    s.net("A", [(r1, "1"), (r4, "2")], trunk=[(76.2, 59.69), (76.2, 44.45)])
    s.net("B", [(r3, "2"), (r4, "1")], trunk=[(54.61, 57.15), (76.2, 57.15), (76.2, 50.8)])
    s.net("C", [(r1, "2"), (r3, "1")])
    try:
        s.write(os.path.join(OUT, "corridor_turn.kicad_sch"))
    except Exception as e:  # RouteError
        assert "approach" in str(e) or "overlaps" in str(e), e
        return
    raise AssertionError("a trunk that turns on another net's pin corridor must be refused")


if __name__ == "__main__":
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("PASS", name)
            except Exception:
                fails += 1
                print("FAIL", name)
                traceback.print_exc()
    print("%d failed" % fails)
    sys.exit(1 if fails else 0)
