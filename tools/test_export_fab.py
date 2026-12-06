"""Tests for the JLCPCB fab outputs. Run with KiCad's python:
   "C:\\Program Files\\KiCad\\10.0\\bin\\python.exe" tools/test_export_fab.py
"""
import csv
import os
import sys
import tempfile
import traceback
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import export_fab  # noqa: E402
import kicadcli  # noqa: E402

OUT = os.path.join(tempfile.gettempdir(), "parasustain_fab_test")
_done = []


def out():
    if not _done:
        _done.append(export_fab.export(OUT))
    return OUT


def fitted():
    comps = kicadcli.netlist_components(export_fab.SCH)
    return {r for r, c in comps.items() if not c.get("dnp")}, {r for r, c in comps.items() if c.get("dnp")}


def rows(name):
    with open(os.path.join(out(), name), newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_every_output_exists_and_is_not_empty():
    for name in export_fab.OUTPUTS:
        p = os.path.join(out(), name)
        assert os.path.isfile(p) and os.path.getsize(p) > 0, name


def test_gerber_zip_has_every_layer_and_both_drill_files():
    with zipfile.ZipFile(os.path.join(out(), export_fab.GERBER_ZIP)) as z:
        names = z.namelist()
    for layer in ("F_Cu", "In1_Cu", "In2_Cu", "B_Cu", "F_Mask", "B_Mask", "F_Paste", "F_Silkscreen", "Edge_Cuts",
                  "-PTH.drl", "-NPTH.drl"):
        assert any(layer in n for n in names), (layer, names)


def test_bom_lists_every_fitted_part_once_with_an_mpn():
    want, dnp = fitted()
    got = []
    for r in rows(export_fab.BOM):
        assert r["MPN"].strip(), r
        refs = [x.strip() for x in r["Designator"].split(",")]
        assert int(r["Quantity"]) == len(refs), r
        got += refs
    assert sorted(got) == sorted(want), (set(got) ^ want)
    assert not dnp & set(got), dnp & set(got)


def test_bom_gives_every_line_an_lcsc_part_number():
    # JLCPCB matches BOM lines to its parts library by this column; a blank or malformed one is left unplaced
    import re
    rs = rows(export_fab.BOM)
    assert "LCSC Part #" in rs[0], list(rs[0].keys())
    bad = [(r["Designator"], r["MPN"], r["LCSC Part #"]) for r in rs if not re.fullmatch(r"C\d+", r["LCSC Part #"])]
    assert not bad, bad


def test_cpl_places_every_fitted_part_on_top():
    want, dnp = fitted()
    rs = rows(export_fab.CPL)
    assert list(rs[0].keys()) == ["Designator", "Mid X", "Mid Y", "Layer", "Rotation"], list(rs[0].keys())
    assert sorted(r["Designator"] for r in rs) == sorted(want)
    assert all(r["Layer"] == "Top" for r in rs)
    for r in rs:
        float(r["Mid X"]), float(r["Mid Y"]), float(r["Rotation"])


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
