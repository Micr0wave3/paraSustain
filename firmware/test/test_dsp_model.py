"""Tests of the sustainer DSP, run on dsp_model.py (an operation-for-operation Python copy of src/dsp.c).

   python firmware/test/test_dsp_model.py [test_name ...]
"""
import math
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dsp_model as m  # noqa: E402

FS = m.FS


def sine(f, dbfs, seconds, phase=0.0):
    """Q31 I2S words of a sine with the given peak level."""
    a = 10 ** (dbfs / 20) * (2 ** 31 - 256)
    n = int(seconds * FS)
    return [int(a * math.sin(2 * math.pi * f * i / FS + phase)) & ~0xFF for i in range(n)]


def peak_db(xs, full):
    p = max(abs(x) for x in xs)
    return -999.0 if p == 0 else 20 * math.log10(p / full)


def run(mode, xs, intensity=1.0, **over):
    p = m.defaults()
    p.update(over)
    d = m.Dsp(m.coefs(p, mode))
    d.on = 1
    d.intensity_q16 = int(intensity * 65536)
    out = d.process(xs, taps=True)
    return d, out, p


def test_agc_reaches_its_target_within_200ms():
    # every string's range, quiet to loud picking: the AGC stage settles on the target before 200 ms
    for f in (82.4, 330.0, 1000.0):
        for level in (-40.0, -25.0, -10.0):
            d, out, p = run(m.MODE_FUND, sine(f, level, 0.5))
            settled = d.taps["agc"][int(0.2 * FS):]
            got = peak_db(settled, m.Q27_FULL)
            assert abs(got - p["target_db"]) < 1.5, (f, level, got, p["target_db"])


def test_intensity_scales_the_target():
    for intensity in (0.5, 0.25):
        d, out, p = run(m.MODE_FUND, sine(220.0, -25.0, 0.5), intensity=intensity)
        got = peak_db(d.taps["agc"][int(0.2 * FS):], m.Q27_FULL)
        want = p["target_db"] + 20 * math.log10(intensity)
        assert abs(got - want) < 1.5, (intensity, got, want)


def test_gate_closes_below_its_threshold():
    # hum and hiss well under the gate must not be pumped up to the target
    d, out, p = run(m.MODE_FUND, sine(220.0, m.defaults()["gate_db"] - 15, 0.4))
    assert max(abs(x) for x in out[int(0.2 * FS):]) == 0, peak_db(out[int(0.2 * FS):], 2 ** 31)
    assert d.gate_on == 0


def test_gate_closes_when_a_note_dies():
    loud = sine(220.0, -20.0, 0.3)
    quiet = [0] * int(0.6 * FS)
    d, out, p = run(m.MODE_FUND, loud + quiet)
    assert max(abs(x) for x in out[-int(0.1 * FS):]) == 0
    assert d.gate_on == 0


def test_band_limit_passes_the_strings_and_stops_the_rest():
    def gain_db(f):
        d, out, p = run(m.MODE_FUND, sine(f, -20.0, 0.6))
        return peak_db(d.taps["band"][int(0.4 * FS):], m.Q27_FULL) + 20.0
    for f in (150.0, 400.0, 800.0):
        assert abs(gain_db(f)) < 1.5, (f, gain_db(f))
    assert gain_db(20.0) < -10.0, gain_db(20.0)
    assert gain_db(10000.0) < -18.0, gain_db(10000.0)


def test_harmonic_mode_drives_inverted_and_fundamental_mode_in_phase():
    xs = sine(1000.0, -20.0, 0.4)
    for mode, sign in ((m.MODE_FUND, 1), (m.MODE_HARM, -1), (m.MODE_MIX, 1)):
        d, out, p = run(mode, xs, lead_hz=0)
        tail = slice(int(0.3 * FS), None)
        corr = sum(a * b for a, b in zip(d.taps["band"][tail], d.taps["agc"][tail]))
        assert corr * sign > 0, (mode, corr)


def test_phase_lead_advances_the_drive_near_the_coil_corner():
    f = 560.0
    d, out, p = run(m.MODE_FUND, sine(f, -20.0, 0.4), lead_hz=f)
    tail = slice(int(0.3 * FS), None)
    a, b = d.taps["agc"][tail], d.taps["lead"][tail]
    # phase of b relative to a from the in-phase / quadrature correlations
    n = len(a)
    ci = sum(x * y for x, y in zip(a, b)) / n
    sa = [a[(i + int(FS / f / 4)) % n] for i in range(n)]          # a quarter period later: a advanced 90 deg
    cq = sum(x * y for x, y in zip(sa, b)) / n
    lead_deg = math.degrees(math.atan2(cq, ci))                    # b = sin(wt + phi): ci ~ cos phi, cq ~ sin phi
    want = math.degrees(math.atan(1.0) - math.atan(1.0 / m.LEAD_RATIO))  # zero at f, pole at 4 f: 31 deg
    assert abs(lead_deg - want) < 8.0, (lead_deg, want)


def test_output_never_exceeds_the_limiter_ceiling():
    # a full-scale square at full intensity and maximum gain: no int32 overflow, nothing over the ceiling
    sq = [(2 ** 31 - 256) if (i // 60) % 2 else -(2 ** 31 - 256) for i in range(int(0.3 * FS))]
    for mode in (m.MODE_FUND, m.MODE_MIX, m.MODE_HARM):
        d, out, p = run(mode, sq, gain_max_db=m.PARAM_RANGE["gain_max_db"][1], limit_db=0)
        ceiling = m.coefs(p, mode)["limit"] * 16
        assert max(abs(x) for x in out) <= ceiling, (mode, max(abs(x) for x in out), ceiling)


def test_off_is_silent_and_restarts_from_zero_gain():
    xs = sine(220.0, -20.0, 0.3)
    p = m.defaults()
    d = m.Dsp(m.coefs(p, m.MODE_FUND))
    d.intensity_q16 = 65536
    d.on = 0
    assert all(y == 0 for y in d.process(xs))
    assert d.gain == 0


def test_off_still_tracks_the_pickup_level_for_status():
    # status reports the pickup level and the gate while the drive is off: the front end keeps listening
    p = m.defaults()
    d = m.Dsp(m.coefs(p, m.MODE_FUND))
    d.on = 0
    d.process(sine(220.0, -20.0, 0.3))
    level = 20 * math.log10(max(d.in_env, 1) / m.Q27_FULL)
    assert abs(level - -20.0) < 2.0, level
    assert d.gate_on == 1
    d.process([0] * int(0.5 * FS))
    assert d.gate_on == 0


def test_polarity_takes_only_plus_or_minus_one():
    # 0 lies inside polarity's -1..1 range but is no polarity: set refuses it, and a stored 0 falls back
    assert m.param_valid("polarity", 1) and m.param_valid("polarity", -1)
    assert not m.param_valid("polarity", 0)
    for name, (lo, hi) in m.PARAM_RANGE.items():
        assert not m.param_valid(name, lo - 1) and not m.param_valid(name, hi + 1), name
        assert m.param_valid(name, m.defaults()[name]), name
        if name != "polarity":
            assert all(m.param_valid(name, v) for v in (lo, (lo + hi) // 2, hi)), name


def test_coefficients_stay_in_range_over_every_parameter_range():
    for name, (lo, hi) in m.PARAM_RANGE.items():
        for v in (lo, hi):
            p = m.defaults()
            p[name] = v
            for mode in (m.MODE_FUND, m.MODE_MIX, m.MODE_HARM):
                c = m.coefs(p, mode)
                for k in ("k_dc", "k_hp", "k_lp", "k_harm", "k_att", "k_rel", "k_gate", "k_up", "k_down"):
                    assert 0 < c[k] < 2 ** 31, (name, v, k, c[k])     # 0 < k < 1: every one-pole is stable
                assert 0 <= c["k_lead"] < 2 ** 31
                assert 0 < c["gain_max_q24"] < 2 ** 31, (name, v)
                assert 0 < c["knee"] < c["limit"] < 2 ** 27, (name, v)
                assert 0 < c["gate_close"] < c["gate_open"] < 2 ** 27


def test_model_constants_match_dsp_h():
    import re
    with open(os.path.join(os.path.dirname(m.PARAMS_C), "dsp.h"), encoding="utf-8") as f:
        defs = dict(re.findall(r"#define DSP_(\w+)\s+(\d+)\b", f.read()))
    model = {"FS": m.FS, "DC_HZ": m.DC_HZ, "IN_RELEASE_MS": m.IN_RELEASE_MS, "GATE_MS": m.GATE_MS,
             "GATE_HYST_DB": m.GATE_HYST_DB, "GAIN_UP_MS": m.GAIN_UP_MS, "GAIN_DOWN_MS": m.GAIN_DOWN_MS,
             "GAIN_EVERY": m.GAIN_EVERY, "LEAD_RATIO": m.LEAD_RATIO}
    assert set(defs) == set(model), set(defs) ^ set(model)
    for k, v in model.items():
        assert int(defs[k]) == v, (k, defs[k], v)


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
