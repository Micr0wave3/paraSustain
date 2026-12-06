"""Design-value test: the guitar's passive signal must not be loaded when the board is unpowered.

   With the battery dead or removed (cable still in), the TLV9062 is unpowered and its input ESD diodes clamp at about
   +-0.5 V.  The pickup hot reaches them through the 100 nF coupling cap and the series resistor, so that resistor
   alone sets how hard loud peaks get clipped.  Run with any python (it only calls kicad-cli):
   python tools/test_input_isolation.py
"""
import os
import re
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kicadcli  # noqa: E402

SCH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "hardware", "paraSustain.kicad_sch")
PICKUP_PINS = ("J2.2", "J2.3")          # bridge hot, aux hot
CLAMP_V = 0.5                           # unpowered op-amp input clamp
PEAK_V = 2.0                            # a hot humbucker, hard pick
MAX_CLAMP_A = 10e-6                     # about the load of a 220k pot at that peak: inaudible


def ohms(value):
    m = re.match(r"([\d.]+)\s*([RkKM]?)", value)
    return float(m.group(1)) * {"": 1, "R": 1, "k": 1e3, "K": 1e3, "M": 1e6}[m.group(2)]


def series_resistors():
    """{pickup pin: (resistor ref, value)} for the resistor between each pickup's coupling cap and the op-amp."""
    nets, comps = kicadcli.netlist(SCH), kicadcli.netlist_components(SCH)
    net_of = {pin: name for name, pins in nets.items() for pin in pins}

    def other_pin(ref, pin):
        return [p for name, pins in nets.items() for p in pins if p.split(".")[0] == ref and p != pin][0]

    found = {}
    for jp in PICKUP_PINS:
        for cap in [p for p in nets[net_of[jp]] if p.startswith("C")]:
            for rp in [p for p in nets[net_of[other_pin(cap.split(".")[0], cap)]] if p.startswith("R")]:
                far = nets[net_of[other_pin(rp.split(".")[0], rp)]]
                if any(p.startswith("U3.") for p in far):
                    ref = rp.split(".")[0]
                    found[jp] = (ref, comps[ref]["value"])
    return found


def test_each_pickup_tap_reaches_the_op_amp_through_one_series_resistor():
    found = series_resistors()
    assert set(found) == set(PICKUP_PINS), found


def test_an_unpowered_board_barely_loads_the_pickup():
    for jp, (ref, value) in series_resistors().items():
        clamp = (PEAK_V - CLAMP_V) / ohms(value)
        assert clamp <= MAX_CLAMP_A, (jp, ref, value, "%.0f uA" % (clamp * 1e6))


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
