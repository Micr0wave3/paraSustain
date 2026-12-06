"""Operation-for-operation Python copy of firmware/src/dsp.c, for testing the DSP without an ARM toolchain.

Integer semantics follow the C: `>>` is an arithmetic (floor) shift, every value the C keeps in an int32 is
checked to fit one, and the only divisions are of non-negative numbers (so floor == C truncation).
Parameter defaults and ranges are read from firmware/src/params.c, the firmware's own table.
"""
import math
import os
import re

FS = 48000
Q27_FULL = (1 << 27) - 1
Q24_ONE = 1 << 24
DC_HZ = 10
IN_RELEASE_MS = 50
GATE_MS = 10
GATE_HYST_DB = 3
GAIN_UP_MS = 30
GAIN_DOWN_MS = 1
GAIN_EVERY = 16
LEAD_RATIO = 4
MODE_FUND, MODE_MIX, MODE_HARM = 0, 1, 2
INT32_MAX = 2 ** 31 - 1

PARAMS_C = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "params.c")


def _table():
    rows = {}
    with open(PARAMS_C, encoding="utf-8") as f:
        for m in re.finditer(r'\{"(\w+)",\s*(-?\d+),\s*(-?\d+),\s*(-?\d+),\s*(-?\d+),', f.read()):
            name, _slot, lo, hi, de = m.groups()
            rows[name] = (int(lo), int(hi), int(de))
    return rows


_TABLE = _table()
PARAM_RANGE = {k: (lo, hi) for k, (lo, hi, _d) in _TABLE.items()}


def defaults():
    return {k: d for k, (_lo, _hi, d) in _TABLE.items()}


def param_valid(name, v):
    """params_valid() in params.c: inside the range, and polarity is +1 or -1 (never 0)."""
    lo, hi = PARAM_RANGE[name]
    return lo <= v <= hi and not (name == "polarity" and v == 0)


def i32(v):
    assert -2 ** 31 <= v <= INT32_MAX, "int32 overflow: %d" % v
    return v


def q31(v):
    if v <= 0.0:
        return 0
    s = v * 2147483648.0 + 0.5
    return INT32_MAX if s >= 2147483647.0 else int(s)


def k_hz(hz):
    return q31(1.0 - math.exp(-2.0 * math.pi * hz / FS))


def k_ms(ms):
    return q31(1.0 - math.exp(-1000.0 / (ms * FS)))


def amp_q27(db):
    s = 10.0 ** (db / 20.0) * Q27_FULL + 0.5
    return Q27_FULL if s >= Q27_FULL else int(s)


def coefs(p, mode):
    c = {"k_dc": k_hz(DC_HZ), "k_hp": k_hz(p["hpf_hz"]), "k_lp": k_hz(p["lpf_hz"]), "k_harm": k_hz(p["harm_hz"]),
         "k_att": k_ms(p["attack_ms"]), "k_rel": k_ms(p["release_ms"]), "k_in_rel": k_ms(IN_RELEASE_MS),
         "k_gate": k_ms(GATE_MS), "k_up": k_ms(GAIN_UP_MS), "k_down": k_ms(GAIN_DOWN_MS)}
    if p["lead_hz"] > 0:
        c["k_lead"] = k_hz(float(LEAD_RATIO) * p["lead_hz"])
        c["lead_q16"] = (LEAD_RATIO - 1) << 16
    else:
        c["k_lead"] = 0
        c["lead_q16"] = 0
    c["gate_open"] = amp_q27(p["gate_db"] + GATE_HYST_DB)
    c["gate_close"] = amp_q27(p["gate_db"] - GATE_HYST_DB)
    c["target_max"] = amp_q27(p["target_db"])
    g = 10.0 ** (p["gain_max_db"] / 20.0) * Q24_ONE + 0.5
    c["gain_max_q24"] = INT32_MAX if g >= 2147483647.0 else int(g)
    c["limit"] = amp_q27(p["limit_db"])
    c["knee"] = c["limit"] // 2
    c["mode"] = mode
    c["polarity"] = -1 if p["polarity"] < 0 else 1
    return c


def mul31(a, k):
    return i32((i32(a) * k) >> 31)


def clamp(v, lim):
    return lim if v > lim else (-lim if v < -lim else v)


class Dsp:
    def __init__(self, c):
        self.c = c
        self.dc = self.hp = self.lp1 = self.lp2 = self.harm = self.lead = 0
        self.in_env = self.env = 0
        self.gain = self.gain_want = self.gate_g = 0
        self.gate_on = 0
        self.n = 0
        self.intensity_q16 = 0
        self.on = 0
        self.taps = {}

    def process(self, in_r, taps=False):
        c = self.c
        out = []
        tap = {"band": [], "agc": [], "lead": []} if taps else None
        for word in in_r:
            x = i32(word) >> 4

            self.dc = i32(self.dc + mul31(x - self.dc, c["k_dc"]))
            h = i32(x - self.dc)
            self.hp = i32(self.hp + mul31(h - self.hp, c["k_hp"]))
            h = i32(h - self.hp)
            self.lp1 = i32(self.lp1 + mul31(h - self.lp1, c["k_lp"]))
            self.lp2 = i32(self.lp2 + mul31(self.lp1 - self.lp2, c["k_lp"]))
            band = clamp(self.lp2, 1 << 28)

            a = -band if band < 0 else band
            self.in_env = i32(self.in_env + mul31(a - self.in_env, c["k_att"] if a > self.in_env else c["k_in_rel"]))
            if self.in_env > c["gate_open"]:
                self.gate_on = 1
            elif self.in_env < c["gate_close"]:
                self.gate_on = 0

            if not self.on:
                self.gain = self.gain_want = self.gate_g = 0
                out.append(0)
                continue

            self.harm = i32(self.harm + mul31(band - self.harm, c["k_harm"]))
            hb = i32(band - self.harm)
            if c["mode"] == MODE_HARM:
                mm = i32(-2 * hb)
            elif c["mode"] == MODE_MIX:
                mm = i32(band + hb)
            else:
                mm = band

            am = -mm if mm < 0 else mm
            self.env = i32(self.env + mul31(am - self.env, c["k_att"] if am > self.env else c["k_rel"]))
            self.n += 1
            if self.n >= GAIN_EVERY:
                self.n = 0
                want = 0
                if self.gate_on:
                    target = i32((c["target_max"] * self.intensity_q16) >> 16)
                    g = (target << 24) // (self.env if self.env > 0 else 1)
                    want = c["gain_max_q24"] if g > c["gain_max_q24"] else g
                self.gain_want = i32(want)
            k = c["k_down"] if (self.gain_want < self.gain and self.gate_on) else c["k_up"]
            self.gain = i32(self.gain + mul31(self.gain_want - self.gain, k))
            self.gate_g = i32(self.gate_g + mul31((Q24_ONE if self.gate_on else 0) - self.gate_g, c["k_gate"]))
            y = (mm * self.gain) >> 24
            y = (y * self.gate_g) >> 24
            v = clamp(y, 1 << 29)

            if self.gain == 0 or self.gate_g == 0:
                self.lead = 0
            self.lead = i32(self.lead + mul31(v - self.lead, c["k_lead"]))
            z = clamp(v + ((i32(v - self.lead) * c["lead_q16"]) >> 16), 1 << 30)
            pre = z

            az = -z if z < 0 else z
            if az > c["knee"]:
                d = az - c["knee"]
                hr = c["limit"] - c["knee"]
                az = c["knee"] + (hr * d) // (hr + d)
            z = -az if z < 0 else az
            out.append(i32(z * c["polarity"] * 16))
            if taps:
                tap["band"].append(band)
                tap["agc"].append(v)
                tap["lead"].append(pre)
        if taps:
            self.taps = tap
        return out
