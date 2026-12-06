"""Verify the generated schematic: netlist == intended, ERC errors == 0, no labels/power ports.

Run with KiCad's python:  "C:\\Program Files\\KiCad\\10.0\\bin\\python.exe" tools/verify_schematic.py [sch]
Exit code 0 only when every check passes.
"""
import collections
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kicadcli  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCH = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "hardware", "paraSustain.kicad_sch")


def main():
    ok = True
    with open(SCH + ".expected.json", encoding="utf-8") as f:
        expected = {k: set(v) for k, v in json.load(f).items()}
    actual = kicadcli.netlist(SCH)
    errs = kicadcli.compare_nets(expected, actual)
    print("netlist: %d expected nets, %d actual nets, %d problems" % (len(expected), len(actual), len(errs)))
    for e in errs[:40]:
        print("   ", e)
    ok &= not errs

    viol = kicadcli.erc(SCH)
    by_sev = collections.Counter(v.get("severity") for v in viol)
    print("ERC:", dict(by_sev))
    for v in viol:
        items = "; ".join(i.get("description", "") for i in v.get("items", []))
        print("    [%s] %s: %s | %s" % (v.get("severity"), v.get("type"), v.get("description"), items))
    ok &= by_sev.get("error", 0) == 0

    text = open(SCH, encoding="utf-8").read()
    labels = re.findall(r"\((label|global_label|hierarchical_label) ", text)
    power = [m for m in re.findall(r'\(lib_id "(power:[^"]+)"', text) if m != "power:PWR_FLAG"]
    print("labels:", len(labels), " non-PWR_FLAG power symbols:", len(power))
    ok &= not labels and not power

    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
