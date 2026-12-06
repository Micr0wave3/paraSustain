"""Builds docs/paraSustain-guide.pdf, the printable build and user guide.

Run with any Python 3 (no extra packages):

    python tools/make_guide.py

It writes one self-contained HTML page (text, SVG drawings and the 3D render) to a temp folder and prints it to
PDF with Microsoft Edge or Google Chrome in headless mode. The driver-coil figures are computed below from the
coil's dimensions, so the drawings, tables and text cannot drift apart.
"""
import base64
import html
import math
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_PDF = os.path.join(ROOT, "docs", "paraSustain-guide.pdf")
RENDER = os.path.join(ROOT, "hardware", "fab", "paraSustain-3d-top.png")

BROWSERS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
]

# ----------------------------------------------------------------------------------------------------------------
# Driver coil: every number in the coil chapter comes from here.
# ----------------------------------------------------------------------------------------------------------------
RHO_CU = 0.0172       # ohm * mm^2 / m, copper at 20 C
ALPHA_CU = 0.0039     # resistance rise per C
DENS_CU = 8.96e-3     # g / mm^3

BLADE = (52.0, 3.0, 10.0)      # length (across the strings), thickness, height (mm): a piece of 10 x 3 mm flat bar
CLEARANCE = 0.1                # gap between blade and bobbin wall, per side (mm)
WALL = 0.5                     # bobbin wall (mm)
FLANGE = (70.0, 12.0, 1.0)     # length, width, thickness (mm)
WINDOW_H = 8.0                 # winding height between the flanges (mm) = blade height - 2 flanges
MAGNET = (20.0, 5.0, 2.0)      # each of two NdFeB bars, magnetised through the 2 mm
BASE = (70.0, 38.0, 1.5)       # humbucker-size base plate
D_BARE, D_ENAM = 0.28, 0.31    # wire: copper and overall (grade 1 enamel) diameter (mm)
TURNS = 200
L_TYP, L_LO, L_HI = 2.0e-3, 1.7e-3, 2.6e-3   # inductance estimate with the steel blade (H): see the derivation
AMP_VRMS = 3.0                 # MAX98357A on 5 V, before clipping (design estimate)

TUBE_L = BLADE[0] + 2 * (CLEARANCE + WALL)
TUBE_W = BLADE[1] + 2 * (CLEARANCE + WALL)
assert abs(BLADE[2] - (WINDOW_H + 2 * FLANGE[2])) < 1e-9, "the blade must reach through both flanges"


def turn_len(r):
    """Length (mm) of one turn whose centre lies r mm out from the bobbin wall: straight sides plus rounded corners."""
    return 2 * (TUBE_L + TUBE_W) + 2 * math.pi * r


def wind(d_bare, d_enam, turns):
    per_layer = int(WINDOW_H // d_enam)
    depth = turns / per_layer * d_enam
    mean = turn_len(depth / 2)
    length_m = turns * mean / 1000
    area = math.pi * d_bare ** 2 / 4
    r20 = RHO_CU * length_m / area
    return dict(per_layer=per_layer, layers=math.ceil(turns / per_layer), depth=depth, first=turn_len(d_enam / 2),
                last=turn_len(depth - d_enam / 2), mean=mean, length=length_m, area=area, r20=r20,
                r40=r20 * (1 + ALPHA_CU * 20), mass=area * length_m * 1000 * DENS_CU, r_turn=r20 / turns)


C = wind(D_BARE, D_ENAM, TURNS)
COIL_OUT_L = TUBE_L + 2 * C["depth"]
COIL_OUT_W = TUBE_W + 2 * C["depth"]
LEAD_HZ = C["r20"] / (2 * math.pi * L_TYP)

assert C["per_layer"] == 25 and C["layers"] == 8, C
assert 6.5 < C["r20"] < 7.2, C["r20"]
assert COIL_OUT_W < FLANGE[1] and COIL_OUT_L < FLANGE[0]
assert C["depth"] < (FLANGE[1] - TUBE_W) / 2

# wire gauges that fill this window (8 mm x 3 mm per side, 80 % of square packing)
GAUGES = []
for d, de, awg in ((0.20, 0.227, 32), (0.25, 0.279, 30), (0.28, 0.311, 29), (0.32, 0.353, 28)):
    n_fit = int(0.8 * WINDOW_H * 3.0 / de ** 2)
    r_fit = RHO_CU * n_fit * turn_len(1.5) / 1000 / (math.pi * d ** 2 / 4)
    w200 = wind(d, de, 200) if int(WINDOW_H // de) * 8 >= 200 else None
    GAUGES.append(dict(d=d, awg=awg, n_fit=n_fit, r_fit=r_fit, at_1w=n_fit / math.sqrt(r_fit), v_1w=math.sqrt(r_fit),
                       r200=w200["r20"] if w200 else None))

IMPEDANCE = []
for name, f in (("Low E", 82.4), ("G string", 196.0), ("High E", 329.6), ("High E, 12th fret", 659.3),
                ("", 1000.0)):
    x = 2 * math.pi * f * L_TYP
    z = math.hypot(C["r20"], x)
    IMPEDANCE.append((name, f, z, math.degrees(math.atan2(x, C["r20"])), 1000 / z))


def at_for_power(p):
    return TURNS * math.sqrt(p / C["r20"])


# ----------------------------------------------------------------------------------------------------------------
# small helpers
# ----------------------------------------------------------------------------------------------------------------
def esc(s):
    return html.escape(s, quote=False)


def f1(x):
    return ("%.1f" % x).rstrip("0").rstrip(".") if abs(x - round(x)) < 1e-9 else "%.1f" % x


def num(x, nd=1):
    return ("%." + str(nd) + "f") % x


INK, MUTED, ACCENT, LINE = "#1f2937", "#64748b", "#0e7490", "#334155"
RED, BLACK, BLUE, ORANGE, PURPLE, GREEN = "#d62828", "#1f2937", "#1d4ed8", "#c2410c", "#6d28d9", "#15803d"


def arrow_defs(pid, color=LINE):
    return ('<defs><marker id="%s" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
            'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="%s"/></marker></defs>' % (pid, color))


# ----------------------------------------------------------------------------------------------------------------
# Figures
# ----------------------------------------------------------------------------------------------------------------
def svg_loop():
    items = [("Bridge pickup", "hears the string"), ("Buffer  U3", "2.7 MΩ: tone", "unchanged"),
             ("ADC  U4", "PCM1808", "24-bit, 48 kHz"), ("RP2040  U6", "filters, AGC,", "phase"),
             ("Amp  U5", "MAX98357A", "class-D"), ("Driver coil", "pushes the string")]
    s = ['<svg viewBox="0 0 700 168" xmlns="http://www.w3.org/2000/svg" class="fig">', arrow_defs("aLoop")]
    s.append('<rect x="6" y="40" width="62" height="58" rx="6" fill="#fff7ed" stroke="%s"/>' % ORANGE)
    s.append('<path d="M14,69 q6,-14 12,0 t12,0 t12,0 t12,0" fill="none" stroke="%s" stroke-width="2"/>' % ORANGE)
    s.append('<text x="37" y="92" class="t9" text-anchor="middle">string</text>')
    for i, it in enumerate(items):
        x = 84 + i * 102
        fill = "#ecfeff" if i in (2, 3) else "#f1f5f9"
        s.append('<rect x="%d" y="40" width="88" height="58" rx="6" fill="%s" stroke="%s"/>' % (x, fill, LINE))
        s.append('<text x="%d" y="60" class="t10b" text-anchor="middle">%s</text>' % (x + 44, esc(it[0])))
        for k, sub in enumerate(it[1:]):
            s.append('<text x="%d" y="%d" class="t9 mut" text-anchor="middle">%s</text>' % (x + 44, 76 + 12 * k,
                                                                                          esc(sub)))
        x0 = 68 if i == 0 else x - 14
        s.append('<line x1="%d" y1="69" x2="%d" y2="69" stroke="%s" stroke-width="1.5" marker-end="url(#aLoop)"/>'
                 % (x0, x, LINE))
    s.append('<path d="M638,98 V140 H37 V100" fill="none" stroke="%s" stroke-width="2" '
             'marker-end="url(#aLoop)"/>' % ORANGE)
    s.append('<text x="338" y="134" class="t10" text-anchor="middle" fill="%s">magnetic push at the string\'s own '
             'frequency: a little energy added every cycle</text>' % ORANGE)
    s.append('<text x="338" y="26" class="t9 mut" text-anchor="middle">sound path inside the board (all digital '
             'from the ADC to the amp)</text>')
    s.append('</svg>')
    return "".join(s)


def svg_power():
    def box(x, y, w, h, t, sub=None, fill="#f1f5f9", stroke=LINE):
        out = '<rect x="%d" y="%d" width="%d" height="%d" rx="5" fill="%s" stroke="%s"/>' % (x, y, w, h, fill, stroke)
        ty = y + h / 2 + (4 if not sub else -2)
        out += '<text x="%g" y="%g" class="t10b" text-anchor="middle">%s</text>' % (x + w / 2, ty, esc(t))
        if sub:
            out += '<text x="%g" y="%g" class="t9 mut" text-anchor="middle">%s</text>' % (x + w / 2, ty + 13,
                                                                                         esc(sub))
        return out

    def wire(d, color, w=2):
        return '<path d="%s" fill="none" stroke="%s" stroke-width="%g" marker-end="url(#aPow)"/>' % (d, color, w)

    s = ['<svg viewBox="0 0 700 250" xmlns="http://www.w3.org/2000/svg" class="fig">', arrow_defs("aPow")]
    s.append(box(8, 20, 112, 46, "9 V battery", "switched by the jack", "#fef2f2", RED))
    s.append(box(150, 20, 104, 46, "D1", "reverse protection"))
    s.append(box(284, 20, 118, 46, "U1  5 V buck", "AP63205, ≈90 %"))
    s.append(wire("M120,43 H148", RED))
    s.append(wire("M254,43 H282", RED))
    s.append('<path d="M402,43 H440" stroke="%s" stroke-width="2" fill="none"/>' % ORANGE)
    s.append('<path d="M440,25 V128" stroke="%s" stroke-width="2" fill="none"/>' % ORANGE)
    s.append('<text x="446" y="16" class="t9b" fill="%s">5 V</text>' % ORANGE)
    for k, (t, sub) in enumerate((("U5 class-D amp", "drives the coil"), ("U3 op-amps", "input buffer, 2.5 V bias"),
                                  ("FB1 → U4 VCC", "ADC analog side"))):
        y = 6 + k * 40
        s.append(wire("M440,%d H476" % (y + 19), ORANGE))
        s.append(box(478, y, 214, 36, t, sub))
    s.append(box(8, 150, 112, 46, "USB-C  VBUS", "computer, 5 V", "#eff6ff", BLUE))
    s.append(box(380, 150, 120, 46, "D2  BAT54C", "the higher one wins"))
    s.append(wire("M440,128 V148", ORANGE))
    s.append(wire("M120,173 H378", BLUE))
    s.append(box(540, 150, 152, 46, "U2  3.3 V LDO", "AP2112K"))
    s.append(wire("M500,173 H538", LINE))
    s.append(wire("M616,196 V212", GREEN))
    s.append('<rect x="330" y="214" width="362" height="30" rx="5" fill="#f0fdf4" stroke="%s"/>' % GREEN)
    s.append('<text x="511" y="233" class="t9" text-anchor="middle">3.3 V: RP2040 · flash · 12 MHz crystal · '
             '12.288 MHz oscillator · ADC digital side</text>')
    s.append('<text x="12" y="222" class="t9 mut">USB alone powers only the 3.3 V side:</text>')
    s.append('<text x="12" y="236" class="t9 mut">enough to flash and tune, not to sustain.</text>')
    s.append('</svg>')
    return "".join(s)


def svg_board():
    """Top view of the board, to scale (mm). Positions are the footprint positions from the routed board."""
    s = ['<svg viewBox="-40 -17 146 70" xmlns="http://www.w3.org/2000/svg" class="fig">']
    s.append('<defs><marker id="aDim" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="4" markerHeight="4" '
             'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="%s"/></marker></defs>' % MUTED)
    s.append('<rect x="0" y="0" width="67" height="40" rx="1.2" fill="#2f5d3f" stroke="#1d3b28" '
             'stroke-width="0.3"/>')
    for hx, hy in ((3.5, 3.5), (63.5, 3.5), (3.5, 36.5), (63.5, 36.5)):
        s.append('<circle cx="%g" cy="%g" r="1.6" fill="#fff" stroke="#b6c2b9" stroke-width="0.25"/>' % (hx, hy))
    chips = [(25.12, 17.33, 8.35, 8.35, "RP2040"), (16.61, 15.0, 5.59, 7.79, "ADC"),
             (35.66, 31.55, 4.29, 4.29, "AMP"), (47.21, 8.36, 4.19, 3.49, "BUCK"),
             (42.6, 10.45, 4.19, 3.49, "LDO"), (21.06, 7.25, 5.49, 7.49, "FLASH"), (9.58, 26.2, 6.45, 3.59, "OP-AMP")]
    for x, y, w, h, t in chips:
        s.append('<rect x="%g" y="%g" width="%g" height="%g" rx="0.3" fill="#1c1c1c"/>' % (x + 0.5, y + 0.5, w - 1,
                                                                                         h - 1))
        s.append('<text x="%g" y="%g" font-size="1.25" fill="#e5e7eb" text-anchor="middle">%s</text>'
                 % (x + w / 2, y + h / 2 + 0.45, t))
    s.append('<rect x="52.96" y="8.91" width="3.69" height="3.59" rx="0.3" fill="#3a3a3a"/>')
    for x, y in ((22.75, 27.1), (21.31, 23.48)):
        s.append('<rect x="%g" y="%g" width="3.29" height="2.59" rx="0.3" fill="#d1d5db"/>' % (x, y))
    # connectors
    s.append('<rect x="32.8" y="-0.6" width="9" height="7.6" rx="0.6" fill="#cbd5e1" stroke="#94a3b8" '
             'stroke-width="0.2"/>')
    housings = [(52.3, 2.0, 5.0, 4.6), (2.9, 17.6, 4.8, 9.8), (54.0, 17.1, 4.6, 19.8), (45.3, 32.0, 6.0, 4.4)]
    for x, y, w, h in housings:
        s.append('<rect x="%g" y="%g" width="%g" height="%g" rx="0.4" fill="#f5f5f0" stroke="#a8a29e" '
                 'stroke-width="0.2"/>' % (x, y, w, h))
    pads = [(53.8, 4.3, 1), (55.8, 4.3, 0), (47.3, 34.1, 1), (49.3, 34.1, 0)]
    pads += [(5.4, 19.5 + 2 * i, i == 0) for i in range(4)] + [(56.3, 35 - 2 * i, i == 0) for i in range(9)]
    for x, y, sq in pads:
        if sq:
            s.append('<rect x="%g" y="%g" width="1.3" height="1.3" fill="#d4a017"/>' % (x - 0.65, y - 0.65))
        else:
            s.append('<circle cx="%g" cy="%g" r="0.65" fill="#d4a017"/>' % (x, y))
    for y in (32.5, 33.77, 35.04):
        s.append('<circle cx="29.3" cy="%g" r="0.45" fill="#d4a017"/>' % y)
    for x, y in ((11.3, 7.5), (20.8, 31.1)):
        s.append('<rect x="%g" y="%g" width="6" height="6" rx="0.6" fill="#e5e7eb" stroke="#9ca3af" '
                 'stroke-width="0.2"/><circle cx="%g" cy="%g" r="1.7" fill="#374151"/>' % (x, y, x + 3, y + 3))

    def lab(x, y, t, anchor="start", cls="bl", bold=False):
        w = ' font-weight="600"' if bold else ""
        return '<text x="%g" y="%g" font-size="1.75" text-anchor="%s" fill="%s"%s>%s</text>' % (
            x, y, anchor, INK if cls == "bl" else ACCENT, w, esc(t))

    def lead(*pts):
        return '<polyline points="%s" fill="none" stroke="%s" stroke-width="0.15"/>' % (
            " ".join("%g,%g" % p for p in pts), MUTED)

    # J6, J1 (top)
    s.append(lead((37.3, -0.6), (37.3, -8.2)))
    s.append(lab(37.3, -9.0, "J6  USB-C: computer (flashing, tuning)", "middle", bold=True))
    s.append(lead((57.3, 3.0), (60.2, -3.4)))
    s.append(lab(60.6, -3.6, "J1  battery", bold=True))
    s.append(lab(60.6, -1.4, "1 = +9 V,  2 = GND (to jack sleeve)"))
    # J2 (left)
    s.append(lab(-2.0, 16.6, "J2  pickup", "end", bold=True))
    for i, t in enumerate(("1  GND", "2  BR  (bridge pickup hot)", "3  AUX  (spare input)", "4  GND")):
        y = 19.5 + 2 * i
        s.append(lead((2.9, y), (-1.4, y)))
        s.append(lab(-2.0, y + 0.6, t, "end"))
    # J4 (right), fanned out
    names = {9: "POT HI  (pot top end)", 8: "LED R  (red anode)", 7: "POT  (pot wiper)", 6: "key: leave empty",
             5: "LED G  (green anode)", 4: "MODE B", 3: "MODE A", 2: "ON/OFF switch", 1: "GND  (commons, shield)"}
    s.append(lab(69.6, 8.6, "J4  controls", bold=True))
    for p in range(9, 0, -1):
        py = 35 - 2 * (p - 1)
        ly = 11.2 + (9 - p) * 2.75
        s.append(lead((58.6, py), (60.5, py), (67.6, ly), (69.2, ly)))
        s.append(lab(69.6, ly + 0.6, "%d  %s" % (p, names[p])))
    # J3, J5, buttons
    s.append(lead((48.3, 36.4), (48.3, 43.4)))
    s.append(lab(48.3, 45.4, "J3  COIL: 1 = DRV+,  2 = DRV−", "middle", bold=True))
    s.append(lead((29.3, 35.6), (29.3, 47.6)))
    s.append(lab(29.3, 49.6, "J5  SWD pads (not fitted)", "middle"))
    s.append(lead((23.8, 37.1), (14.5, 43.6)))
    s.append(lab(12.5, 45.4, "SW1  RESET", "middle", bold=True))
    s.append(lead((11.3, 9.8), (-1.4, 9.8)))
    s.append(lab(-2.0, 10.4, "SW2  BOOT", "end", bold=True))
    # dimensions
    s.append('<line x1="0" y1="-13.5" x2="67" y2="-13.5" stroke="%s" stroke-width="0.15" marker-start="url(#aDim)" '
             'marker-end="url(#aDim)"/>' % MUTED)
    s.append('<text x="18" y="-14.2" font-size="1.6" fill="%s" text-anchor="middle">67 mm</text>' % MUTED)
    s.append('<line x1="-35" y1="0" x2="-35" y2="40" stroke="%s" stroke-width="0.15" marker-start="url(#aDim)" '
             'marker-end="url(#aDim)"/>' % MUTED)
    s.append('<text x="-35.8" y="30" font-size="1.6" fill="%s" text-anchor="middle" '
             'transform="rotate(-90 -35.8 30)">40 mm</text>' % MUTED)
    s.append('</svg>')
    return "".join(s)


def svg_wiring():
    s = ['<svg viewBox="0 16 720 856" xmlns="http://www.w3.org/2000/svg" class="fig">']

    def w(d, color, width=2.2, dash=None):
        da = ' stroke-dasharray="%s"' % dash if dash else ""
        return '<path d="%s" fill="none" stroke="%s" stroke-width="%g" stroke-linejoin="round"%s/>' % (
            d, color, width, da)

    def dot(x, y, color=BLACK):
        return '<circle cx="%g" cy="%g" r="3.6" fill="%s"/>' % (x, y, color)

    def t(x, y, text, cls="t10", anchor="start", fill=None):
        f = ' fill="%s"' % fill if fill else ""
        return '<text x="%g" y="%g" class="%s" text-anchor="%s"%s>%s</text>' % (x, y, cls, anchor, f, esc(text))

    # board
    s.append('<rect x="250" y="260" width="220" height="360" rx="8" fill="#eef5ef" stroke="#2f5d3f" '
             'stroke-width="2"/>')
    s.append(t(318, 500, "paraSustain", "t14b", "middle", "#2f5d3f"))
    s.append(t(318, 518, "board", "t10", "middle", "#2f5d3f"))
    # J6 marker
    s.append('<rect x="286" y="255" width="30" height="10" rx="3" fill="#cbd5e1" stroke="#64748b"/>')
    s.append(t(301, 280, "J6 USB-C", "t9", "middle"))
    s.append(t(301, 292, "(computer)", "t9 mut", "middle"))
    # J1
    for x in (400, 440):
        s.append('<rect x="%d" y="255" width="10" height="10" fill="#d4a017"/>' % (x - 5))
    s.append(t(400, 279, "1 +9V", "t9", "middle"))
    s.append(t(440, 279, "2 GND", "t9", "middle"))
    s.append(t(420, 250, "J1", "t9b", "middle"))
    # J2 (left edge)
    j2 = {1: 320, 2: 354, 3: 388, 4: 422}
    s.append(t(258, 304, "J2 pickup", "t9b"))
    for p, txt in ((1, "1 GND"), (2, "2 BR"), (3, "3 AUX (spare)"), (4, "4 GND (spare)")):
        s.append('<rect x="245" y="%d" width="10" height="10" fill="#d4a017"/>' % (j2[p] - 5))
        s.append(t(262, j2[p] + 4, txt, "t9"))
    # J4 (right edge)
    j4 = {p: 320 + (9 - p) * 34 for p in range(1, 10)}
    s.append(t(462, 304, "J4 controls", "t9b", "end"))
    j4txt = {9: "9 POT HI", 8: "8 LED R", 7: "7 POT", 6: "6 key: empty", 5: "5 LED G", 4: "4 MODE B",
             3: "3 MODE A", 2: "2 ON/OFF", 1: "1 GND"}
    for p in range(1, 10):
        s.append('<rect x="465" y="%d" width="10" height="10" fill="%s"/>' % (j4[p] - 5,
                                                                             "#d4a017" if p != 6 else "#cbd5e1"))
        s.append(t(458, j4[p] + 4, j4txt[p], "t9", "end"))
    # J3 (bottom edge)
    for x in (330, 370):
        s.append('<rect x="%d" y="615" width="10" height="10" fill="#d4a017"/>' % (x - 5))
    s.append(t(350, 590, "J3 coil", "t9b", "middle"))
    s.append(t(330, 606, "1", "t9", "middle"))
    s.append(t(370, 606, "2", "t9", "middle"))

    # --- battery and output jack (top) ---
    s.append('<rect x="60" y="70" width="140" height="50" rx="6" fill="#fef2f2" stroke="%s" stroke-width="1.5"/>'
             % RED)
    s.append(t(130, 92, "9 V battery", "t10b", "middle"))
    s.append(t(130, 107, "(snap lead)", "t9 mut", "middle"))
    s.append(t(84, 136, "+", "t12b", "end", RED))
    s.append(t(176, 136, "−", "t12b", "start", BLACK))
    s.append('<rect x="500" y="70" width="140" height="50" rx="6" fill="#f8fafc" stroke="%s" stroke-width="1.5"/>'
             % LINE)
    s.append(t(570, 92, "Output jack", "t10b", "middle"))
    s.append(t(570, 107, "stereo (TRS)", "t9 mut", "middle"))
    for x, lbl in ((520, "T"), (570, "R"), (620, "S")):
        s.append('<rect x="%d" y="120" width="10" height="15" fill="#d4d4d8" stroke="#71717a"/>' % (x - 5))
        s.append(t(x + 8, 133, lbl, "t9b"))
    s.append(t(700, 30, "A mono cable's plug bridges R and S, which", "t9 mut", "end"))
    s.append(t(700, 43, "connects the battery −. Unplug = power off.", "t9 mut", "end"))
    s.append(w("M90,120 V210 H400 V255", RED))                      # + to J1.1
    s.append(w("M170,120 V165 H570 V135", BLACK))                    # - to ring
    s.append(w("M620,135 V225 H440 V255", BLACK))                    # sleeve to J1.2
    s.append(w("M520,135 V150 H486", BLUE))                          # tip stub
    s.append(t(482, 154, "Tip: guitar signal (existing wiring)", "t9", "end", BLUE))
    s.append(t(626, 214, "Sleeve: guitar ground", "t9", "start"))
    s.append(t(300, 192, "battery − goes to the jack's Ring, not to the board", "t9", "middle"))

    # --- bridge pickup and volume pot (left) ---
    s.append('<rect x="40" y="300" width="130" height="70" rx="8" fill="#f8fafc" stroke="%s" stroke-width="1.5"/>'
             % LINE)
    for k in range(6):
        s.append('<circle cx="%d" cy="335" r="4" fill="#9ca3af"/>' % (58 + k * 19))
    s.append(t(105, 362, "bridge humbucker", "t9", "middle"))
    s.append(t(105, 293, "Bridge pickup", "t10b", "middle"))
    s.append(w("M170,320 H245", BLACK))
    s.append(t(176, 314, "ground", "t9"))
    s.append(w("M170,354 H245", BLUE))
    s.append(t(176, 348, "hot", "t9", fill=BLUE))
    s.append(dot(205, 354, BLUE))
    s.append(w("M205,354 V455 H130 V472", BLUE))
    s.append(t(198, 412, "tap here: at the", "t9", "end", BLUE))
    s.append(t(198, 425, "pot's input lug", "t9", "end", BLUE))
    s.append('<rect x="60" y="480" width="90" height="46" rx="16" fill="#f1f5f9" stroke="%s" stroke-width="1.5"/>'
             % LINE)
    for x, n in ((80, "1"), (105, "2"), (130, "3")):
        s.append(t(x, 495, n, "t9b", "middle"))
    for x in (80, 105, 130):
        s.append('<rect x="%d" y="472" width="6" height="9" fill="#a1a1aa"/>' % (x - 3))
    s.append(t(105, 516, "bridge volume", "t9", "middle"))
    s.append(t(40, 546, "lug 3 = input (pickup hot)", "t9 mut"))
    s.append(t(40, 559, "lug 2 = wiper → tone → jack tip,", "t9 mut"))
    s.append(t(40, 572, "         as before", "t9 mut"))
    s.append(t(40, 585, "lug 1 = ground", "t9 mut"))

    # --- controls (right) ---
    hop = 505
    s.append(w("M475,%d H560" % j4[9], PURPLE))                                       # pot high
    s.append(w("M475,%d H%d A6,6 0 0 1 %d,%d H560" % (j4[7], hop - 6, hop + 6, j4[7]), PURPLE))  # wiper, with hop
    s.append(w("M475,%d H%d V440 H560" % (j4[8], hop), RED, 2))                       # LED red
    s.append(w("M475,%d H560" % j4[5], GREEN, 2))                                     # LED green
    s.append(w("M475,%d H560" % j4[4], PURPLE))
    s.append(w("M475,%d H560" % j4[3], PURPLE))
    s.append(w("M475,%d H560" % j4[2], PURPLE))
    s.append(w("M475,%d H700" % j4[1], BLACK))                                       # GND
    # pot
    s.append('<rect x="560" y="312" width="80" height="86" rx="8" fill="#f1f5f9" stroke="%s" stroke-width="1.5"/>'
             % LINE)
    s.append(t(600, 302, "Intensity pot 10–50 kΩ linear", "t9b", "middle"))
    s.append(t(566, j4[9] + 4, "3 top", "t9"))
    s.append(t(566, j4[7] + 4, "2 wiper", "t9"))
    s.append(t(634, 358, "1", "t9", "end"))
    s.append(w("M640,354 H700", BLACK))
    # LED
    s.append('<rect x="560" y="430" width="80" height="34" rx="6" fill="#f1f5f9" stroke="%s" stroke-width="1.5"/>'
             % LINE)
    s.append(t(600, 424, "Bi-colour LED, common cathode", "t9b", "middle"))
    s.append(t(566, 444, "R", "t9b", fill=RED))
    s.append(t(566, j4[5] + 4, "G", "t9b", fill=GREEN))
    s.append(t(634, 452, "K", "t9b", "end"))
    s.append(w("M640,448 H700", BLACK))
    # mode toggle
    s.append('<rect x="560" y="482" width="80" height="50" rx="6" fill="#f1f5f9" stroke="%s" stroke-width="1.5"/>'
             % LINE)
    s.append(t(600, 476, "Mode switch (old 3-way toggle)", "t9b", "middle"))
    s.append(t(566, j4[4] + 4, "treble", "t9"))
    s.append(t(566, j4[3] + 4, "rhythm", "t9"))
    s.append(t(634, 511, "com", "t9", "end"))
    s.append(w("M640,507 H700", BLACK))
    # on/off
    s.append(t(600, 579, "On/off switch (closed = on)", "t9b", "middle"))
    s.append('<circle cx="566" cy="%d" r="3" fill="none" stroke="%s" stroke-width="1.5"/>' % (j4[2], LINE))
    s.append('<circle cx="634" cy="%d" r="3" fill="none" stroke="%s" stroke-width="1.5"/>' % (j4[2], LINE))
    s.append('<line x1="568" y1="%d" x2="626" y2="%d" stroke="%s" stroke-width="2"/>' % (j4[2] - 1, j4[2] - 14, LINE))
    s.append(w("M637,%d H700" % j4[2], BLACK))
    # ground bus
    s.append(w("M700,354 V660", BLACK))
    for y in (354, 448, 507, j4[2], j4[1], 660):
        if y not in (354, 660):
            s.append(dot(700, y))
    s.append('<text x="712" y="470" class="t9" text-anchor="middle" transform="rotate(90 712 470)">ground'
             '</text>')

    # --- coil (bottom) ---
    def twist(x0, sign):
        pts = []
        for k in range(0, 121, 4):
            y = 640 + k
            pts.append("%g,%g" % (350 + sign * 13 * math.cos(k / 120 * 4 * math.pi), y))
        return '<polyline points="%s" fill="none" stroke="%s" stroke-width="2.2"/>' % (" ".join(pts), ORANGE)

    s.append(w("M330,625 V632 Q330,640 337,640", ORANGE))
    s.append(w("M370,625 V632 Q370,640 363,640", ORANGE))
    s.append(twist(0, 1))
    s.append(twist(0, -1))
    s.append('<rect x="318" y="650" width="64" height="104" rx="14" fill="none" stroke="#6b7280" '
             'stroke-width="1.5" stroke-dasharray="5 4"/>')
    s.append(w("M382,662 H700 V%d" % j4[1], "#6b7280", 1.6, "5 4"))
    s.append(t(392, 678, "shield: connect at the board end only (J4 pin 1)", "t9", fill="#4b5563"))
    s.append(t(392, 744, "shield not connected at the coil (insulate it)", "t9", fill="#4b5563"))
    s.append(t(310, 700, "2-core shielded,", "t9", "end"))
    s.append(t(310, 713, "twisted", "t9", "end"))
    s.append('<rect x="270" y="790" width="160" height="40" rx="8" fill="#fff7ed" stroke="%s" stroke-width="1.5"/>'
             % ORANGE)
    s.append(w("M337,760 Q330,770 330,790", ORANGE))
    s.append(w("M363,760 Q370,770 370,790", ORANGE))
    s.append(t(350, 815, "Driver coil (neck position)", "t10b", "middle"))
    s.append(t(350, 848, "Either wire on either pin: the firmware's polarity test sorts it out.", "t9", "middle"))
    s.append(t(350, 862, "Never connect a coil wire to ground: the amp drives both wires.", "t9b", "middle", ORANGE))

    # legend
    lx, ly = 30, 690
    s.append('<rect x="%d" y="%d" width="196" height="120" rx="6" fill="#fafafa" stroke="#d4d4d8"/>' % (lx - 10,
                                                                                                    ly - 22))
    s.append(t(lx, ly - 6, "Wire colours in this drawing", "t9b"))
    for k, (c, txt, dash) in enumerate(((RED, "+9 V", None), (BLACK, "ground", None), (BLUE, "pickup signal", None),
                                        (PURPLE, "control lines", None), (ORANGE, "coil drive", None),
                                        ("#6b7280", "cable shield", "5 4"))):
        y = ly + 10 + k * 15
        s.append(w("M%d,%d H%d" % (lx, y, lx + 30), c, 2.2, dash))
        s.append(t(lx + 38, y + 4, txt, "t9"))
    s.append('</svg>')
    return "".join(s)


def svg_flash():
    s = ['<svg viewBox="0 0 700 132" xmlns="http://www.w3.org/2000/svg" class="fig">', arrow_defs("aFl")]
    panels = [("1", "Hold BOOT", "keep holding it"), ("2", "Plug in USB-C", "then let go of BOOT"),
              ("3", "Copy parasustain.uf2", "onto the RPI-RP2 drive")]
    for i, (n, t1, t2) in enumerate(panels):
        x = 10 + i * 232
        s.append('<rect x="%d" y="6" width="210" height="120" rx="8" fill="#f8fafc" stroke="#cbd5e1"/>' % x)
        s.append('<circle cx="%d" cy="28" r="12" fill="%s"/>' % (x + 22, ACCENT))
        s.append('<text x="%d" y="33" class="t12b" fill="#fff" text-anchor="middle">%s</text>' % (x + 22, n))
        s.append('<text x="%d" y="33" class="t10b">%s</text>' % (x + 42, esc(t1)))
        s.append('<text x="%d" y="48" class="t9 mut">%s</text>' % (x + 42, esc(t2)))
        if i < 2:
            s.append('<line x1="%d" y1="66" x2="%d" y2="66" stroke="%s" stroke-width="2" marker-end="url(#aFl)"/>'
                     % (x + 212, x + 230, LINE))
    # panel 1: board with BOOT button
    x = 10
    s.append('<rect x="%d" y="62" width="106" height="56" rx="4" fill="#2f5d3f"/>' % (x + 98))
    s.append('<rect x="%d" y="70" width="16" height="16" rx="2" fill="#e5e7eb"/><circle cx="%d" cy="78" r="5" '
             'fill="#374151"/>' % (x + 108, x + 116))
    s.append('<text x="%d" y="98" font-size="9" fill="#fff" text-anchor="middle">BOOT</text>' % (x + 116))
    s.append('<rect x="%d" y="86" width="16" height="16" rx="2" fill="#e5e7eb"/><circle cx="%d" cy="94" r="5" '
             'fill="#374151"/>' % (x + 172, x + 180))
    s.append('<text x="%d" y="113" font-size="9" fill="#fff" text-anchor="middle">RESET</text>' % (x + 180))
    s.append('<circle cx="%d" cy="78" r="11" fill="none" stroke="#f59e0b" stroke-width="2.5"/>' % (x + 116))
    s.append('<text x="%d" y="80" class="t9 mut">or, with USB in:</text><text x="%d" y="94" class="t9 mut">'
             'hold BOOT,</text><text x="%d" y="108" class="t9 mut">tap RESET</text>' % (x + 8, x + 8, x + 8))
    # panel 2: cable
    x = 242
    s.append('<rect x="%d" y="78" width="40" height="18" rx="6" fill="#cbd5e1" stroke="#64748b"/>' % (x + 30))
    s.append('<path d="M%d,87 H%d" stroke="#334155" stroke-width="4"/>' % (x + 70, x + 150))
    s.append('<rect x="%d" y="70" width="40" height="34" rx="3" fill="#e2e8f0" stroke="#64748b"/>' % (x + 150))
    s.append('<text x="%d" y="91" class="t9" text-anchor="middle">PC</text>' % (x + 170))
    s.append('<text x="%d" y="118" class="t9 mut" text-anchor="middle">board</text>' % (x + 50))
    # panel 3: drive
    x = 474
    s.append('<rect x="%d" y="64" width="80" height="50" rx="4" fill="#fff" stroke="#64748b"/>' % (x + 20))
    s.append('<text x="%d" y="80" class="t9b" text-anchor="middle">RPI-RP2</text>' % (x + 60))
    s.append('<text x="%d" y="94" class="t9 mut" text-anchor="middle">USB drive</text>' % (x + 60))
    s.append('<rect x="%d" y="70" width="58" height="34" rx="3" fill="#ecfeff" stroke="%s"/>' % (x + 136, ACCENT))
    s.append('<text x="%d" y="91" class="t9" text-anchor="middle">.uf2</text>' % (x + 165))
    s.append('<line x1="%d" y1="87" x2="%d" y2="87" stroke="%s" stroke-width="2" marker-end="url(#aFl)"/>'
             % (x + 134, x + 102, ACCENT))
    s.append('</svg>')
    return "".join(s)


def dimline(x1, y1, x2, y2, text, tx, ty, mid, size=1.9, rot=0, anchor="middle"):
    tr = ' transform="rotate(%g %g %g)"' % (rot, tx, ty) if rot else ""
    return ('<line x1="%g" y1="%g" x2="%g" y2="%g" stroke="%s" stroke-width="0.14" marker-start="url(#%s)" '
            'marker-end="url(#%s)"/><text x="%g" y="%g" font-size="%g" fill="%s" text-anchor="%s"%s>%s</text>'
            % (x1, y1, x2, y2, LINE, mid, mid, tx, ty, size, INK, anchor, tr, esc(text)))


def svg_coil_views():
    """Top view and front view, to scale (mm)."""
    fl, fw, ft = FLANGE
    bl, bt, bh = BLADE
    cx = 60.0
    s = ['<svg viewBox="0 0 124 71" xmlns="http://www.w3.org/2000/svg" class="fig">']
    s.append('<defs><marker id="aCv" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" '
             'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="%s"/></marker></defs>' % LINE)
    # ---- top view ----
    y0 = 14.0
    s.append('<text x="2" y="5" font-size="2.3" font-weight="600" fill="%s">Top view</text>' % ACCENT)
    s.append('<text x="2" y="8" font-size="1.7" fill="%s">(looking down from the strings)</text>' % MUTED)
    s.append('<rect x="%g" y="%g" width="%g" height="%g" fill="#e5e7eb" stroke="%s" stroke-width="0.2"/>'
             % (cx - fl / 2, y0, fl, fw, LINE))
    s.append('<rect x="%g" y="%g" width="%g" height="%g" rx="2.4" fill="#d9a066" stroke="#9a5b22" '
             'stroke-width="0.2"/>' % (cx - COIL_OUT_L / 2, y0 + fw / 2 - COIL_OUT_W / 2, COIL_OUT_L, COIL_OUT_W))
    s.append('<rect x="%g" y="%g" width="%g" height="%g" fill="#fff" stroke="%s" stroke-width="0.15"/>'
             % (cx - TUBE_L / 2, y0 + fw / 2 - TUBE_W / 2, TUBE_L, TUBE_W, LINE))
    s.append('<rect x="%g" y="%g" width="%g" height="%g" fill="#8b95a5" stroke="%s" stroke-width="0.15"/>'
             % (cx - bl / 2, y0 + fw / 2 - bt / 2, bl, bt, LINE))
    for k in range(6):
        x = cx - 24.5 + 9.8 * k
        s.append('<line x1="%g" y1="%g" x2="%g" y2="%g" stroke="#9ca3af" stroke-width="0.25" '
                 'stroke-dasharray="1 0.8"/>' % (x, y0 - 3.0, x, y0 + fw + 1.8))
    s.append('<text x="%g" y="%g" font-size="1.6" fill="%s" text-anchor="middle">strings (dashed): the blade runs '
             'across all six</text>' % (cx, y0 - 4.6, MUTED))
    s.append(dimline(cx - fl / 2, y0 + fw + 5.5, cx + fl / 2, y0 + fw + 5.5, "70 flange", cx, y0 + fw + 5.0, "aCv"))
    s.append(dimline(cx - COIL_OUT_L / 2, y0 + fw + 9.5, cx + COIL_OUT_L / 2, y0 + fw + 9.5,
                     "≈%s winding" % f1(round(COIL_OUT_L)), cx, y0 + fw + 9.0, "aCv"))
    s.append(dimline(cx + fl / 2 + 3, y0, cx + fl / 2 + 3, y0 + fw, "12", cx + fl / 2 + 4.0, y0 + fw / 2 + 0.7,
                     "aCv", anchor="start"))
    s.append('<polyline points="%g,%g %g,%g %g,%g" fill="none" stroke="%s" stroke-width="0.14"/>'
             % (cx + 10, y0 + fw / 2, cx + 14, y0 - 1.5, cx + 40, y0 - 1.5, MUTED))
    s.append('<text x="%g" y="%g" font-size="1.7" fill="%s">blade 52 × 3 × 10</text>' % (cx + 40.5, y0 - 1.0, INK))
    s.append('<polyline points="%g,%g %g,%g" fill="none" stroke="%s" stroke-width="0.14"/>'
             % (cx - 27, y0 + fw / 2 + 3.0, cx - 33, y0 + fw + 1.5, MUTED))
    s.append('<text x="%g" y="%g" font-size="1.7" fill="%s" text-anchor="end">%d turns</text>'
             % (cx - 33.5, y0 + fw + 2.2, INK, TURNS))
    # ---- front view ----
    y1 = 49.0
    s.append('<text x="2" y="41" font-size="2.3" font-weight="600" fill="%s">Front view</text>' % ACCENT)
    s.append('<text x="2" y="44" font-size="1.7" fill="%s">(from the neck end)</text>' % MUTED)
    for k in range(6):
        s.append('<circle cx="%g" cy="%g" r="0.45" fill="#6b7280"/>' % (cx - 24.5 + 9.8 * k, y1 - 2.3))
    s.append('<text x="%g" y="%g" font-size="1.6" fill="%s" text-anchor="middle">strings, end-on</text>'
             % (cx, y1 - 4.0, MUTED))
    s.append('<rect x="%g" y="%g" width="%g" height="%g" fill="#e5e7eb" stroke="%s" stroke-width="0.2"/>'
             % (cx - fl / 2, y1, fl, ft, LINE))
    s.append('<rect x="%g" y="%g" width="%g" height="%g" fill="#d9a066" stroke="#9a5b22" stroke-width="0.2"/>'
             % (cx - COIL_OUT_L / 2, y1 + ft, COIL_OUT_L, WINDOW_H))
    s.append('<rect x="%g" y="%g" width="%g" height="%g" fill="#e5e7eb" stroke="%s" stroke-width="0.2"/>'
             % (cx - fl / 2, y1 + ft + WINDOW_H, fl, ft, LINE))
    s.append('<rect x="%g" y="%g" width="%g" height="%g" fill="none" stroke="%s" stroke-width="0.2" '
             'stroke-dasharray="1 0.6"/>' % (cx - bl / 2, y1, bl, bh, LINE))
    ml, mw, mt = MAGNET
    for x in (cx - ml - 0.5, cx + 0.5):
        s.append('<rect x="%g" y="%g" width="%g" height="%g" fill="#9ca3af" stroke="%s" stroke-width="0.2"/>'
                 % (x, y1 + bh, ml, mt, LINE))
        s.append('<text x="%g" y="%g" font-size="1.5" fill="#111" text-anchor="middle">N up</text>'
                 % (x + ml / 2, y1 + bh + 1.55))
    s.append('<rect x="%g" y="%g" width="%g" height="%g" fill="#f1f5f9" stroke="%s" stroke-width="0.2"/>'
             % (cx - BASE[0] / 2, y1 + bh + mt, BASE[0], BASE[2], LINE))
    xr = cx + fl / 2 + 2.5
    s.append(dimline(xr, y1 + ft, xr, y1 + ft + WINDOW_H, "8 winding", xr + 1.0, y1 + ft + 4.6, "aCv",
                     anchor="start"))
    xr2 = cx - fl / 2 - 2.5
    s.append(dimline(xr2, y1, xr2, y1 + bh, "10 bobbin", xr2 - 1.0, y1 + 5.6, "aCv", anchor="end"))
    s.append(dimline(xr2, y1 + bh, xr2, y1 + bh + mt, "", 0, 0, "aCv"))
    s.append('<text x="%g" y="%g" font-size="1.7" fill="%s" text-anchor="end">2 magnet</text>'
             % (xr2 - 1.0, y1 + bh + 1.6, INK))
    s.append('<text x="%g" y="%g" font-size="1.7" fill="%s" text-anchor="end">1.5 base plate</text>'
             % (xr2 - 1.0, y1 + bh + mt + 1.7, INK))
    s.append('<text x="%g" y="%g" font-size="1.7" fill="%s" text-anchor="start">1 flange (top and bottom)</text>'
             % (xr + 1.0, y1 + 0.6, INK))
    s.append('<text x="%g" y="%g" font-size="1.6" fill="%s" text-anchor="middle">blade (dashed) reaches through '
             'both flanges; two 20 × 5 × 2 magnets under it, same pole up</text>' % (cx, y1 + bh + mt + 6.2, MUTED))
    s.append('<text x="%g" y="%g" font-size="1.6" fill="%s" text-anchor="middle">base plate 70 × 38 mm (humbucker '
             'size) mounts in the neck pickup ring</text>' % (cx, y1 + bh + mt + 8.6, MUTED))
    s.append('</svg>')
    return "".join(s)


def svg_coil_section():
    """Cross-section across the blade, enlarged (mm)."""
    fl, fw, ft = FLANGE
    bl, bt, bh = BLADE
    c = fw / 2
    s = ['<svg viewBox="-22 -7 64 27" xmlns="http://www.w3.org/2000/svg" class="fig">']
    s.append('<defs><marker id="aCs" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="4" markerHeight="4" '
             'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="%s"/></marker>' % LINE)
    s.append('<pattern id="hatch" width="0.6" height="0.6" patternUnits="userSpaceOnUse" '
             'patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="0.6" stroke="#64748b" '
             'stroke-width="0.12"/></pattern></defs>')
    gap = 2.25
    s.append('<line x1="-20" y1="%g" x2="32" y2="%g" stroke="#6b7280" stroke-width="0.35"/>' % (-gap, -gap))
    s.append('<text x="-20" y="%g" font-size="1.05" fill="%s">string (held at the last fret)</text>'
             % (-gap - 0.6, MUTED))
    s.append(dimline(-1.5, -gap, -1.5, 0, "", 0, 0, "aCs"))
    s.append('<text x="-2.0" y="-0.6" font-size="1.05" fill="%s" text-anchor="end">2–2.5</text>' % INK)
    tube_x0 = c - TUBE_W / 2
    tube_x1 = c + TUBE_W / 2
    s.append('<rect x="0" y="0" width="%g" height="%g" fill="#e5e7eb" stroke="%s" stroke-width="0.08"/>'
             % (fw, ft, LINE))
    s.append('<rect x="0" y="%g" width="%g" height="%g" fill="#e5e7eb" stroke="%s" stroke-width="0.08"/>'
             % (ft + WINDOW_H, fw, ft, LINE))
    s.append('<rect x="%g" y="0" width="%g" height="%g" fill="#e5e7eb" stroke="%s" stroke-width="0.06"/>'
             % (tube_x0, TUBE_W, bh, LINE))
    s.append('<rect x="%g" y="0" width="%g" height="%g" fill="url(#hatch)" stroke="%s" stroke-width="0.08"/>'
             % (c - bt / 2, bt, bh, LINE))
    s.append('<rect x="%g" y="0" width="%g" height="%g" fill="#8b95a5" fill-opacity="0.55"/>' % (c - bt / 2, bt, bh))
    r = D_ENAM / 2
    for side in (-1, 1):
        for layer in range(C["layers"]):
            for k in range(C["per_layer"]):
                x = (tube_x0 - r - layer * D_ENAM) if side < 0 else (tube_x1 + r + layer * D_ENAM)
                y = ft + r + k * D_ENAM
                s.append('<circle cx="%.3f" cy="%.3f" r="%.3f" fill="#d9a066" stroke="#9a5b22" '
                         'stroke-width="0.03"/>' % (x, y, r * 0.96))
    ml, mw, mt = MAGNET
    s.append('<rect x="%g" y="%g" width="%g" height="%g" fill="#9ca3af" stroke="%s" stroke-width="0.08"/>'
             % (c - mw / 2, bh, mw, mt, LINE))
    s.append('<text x="%g" y="%g" font-size="1.0" fill="#111" text-anchor="middle">N</text>' % (c, bh + 0.95))
    s.append('<text x="%g" y="%g" font-size="1.0" fill="#111" text-anchor="middle">S</text>' % (c, bh + 1.9))
    s.append('<rect x="-3" y="%g" width="18" height="%g" fill="#f1f5f9" stroke="%s" stroke-width="0.08"/>'
             % (bh + mt, BASE[2], LINE))
    # dimensions
    s.append(dimline(0, -4.6, fw, -4.6, "12 flange width", c, -5.1, "aCs", 1.05))
    s.append(dimline(c - bt / 2, bh + mt + BASE[2] + 1.6, c + bt / 2, bh + mt + BASE[2] + 1.6, "", 0, 0, "aCs"))
    s.append('<text x="%g" y="%g" font-size="1.05" fill="%s" text-anchor="middle">blade 3</text>'
             % (c, bh + mt + BASE[2] + 3.0, INK))
    xw0 = tube_x1
    xw1 = tube_x1 + C["depth"]
    s.append(dimline(xw0, -1.1, xw1, -1.1, "", 0, 0, "aCs"))
    s.append('<text x="%g" y="%g" font-size="1.05" fill="%s" text-anchor="middle">2.5</text>'
             % ((xw0 + xw1) / 2, -1.5, INK))
    s.append(dimline(fw + 1.2, ft, fw + 1.2, ft + WINDOW_H, "", 0, 0, "aCs"))
    s.append(dimline(fw + 7.6, 0, fw + 7.6, bh, "", 0, 0, "aCs"))
    lbls = [(fw + 1.9, ft + 4.4, "8 window"), (fw + 8.3, 5.4, "10 bobbin = blade height"),
            (fw + 1.9, 0.75, "1 flange"), (9.6, bh + 1.45, "magnet 5 wide × 2, N (or S) up"),
            (15.8, bh + mt + 1.1, "base plate (70 × 38)")]
    for x, y, t in lbls:
        s.append('<text x="%g" y="%g" font-size="1.05" fill="%s">%s</text>' % (x, y, INK, esc(t)))
    # left callouts
    s.append('<polyline points="%g,%g -4,%g" fill="none" stroke="%s" stroke-width="0.06"/>'
             % (tube_x0 - 0.2, 3.0, 3.0, MUTED))
    s.append('<text x="-4.4" y="3.35" font-size="1.05" fill="%s" text-anchor="end">bobbin wall 0.5</text>' % INK)
    s.append('<polyline points="%g,%g -4,%g" fill="none" stroke="%s" stroke-width="0.06"/>'
             % (tube_x0 - 1.4, 6.0, 6.0, MUTED))
    s.append('<text x="-4.4" y="5.8" font-size="1.05" fill="%s" text-anchor="end">0.28 mm wire, 25 turns</text>' % INK)
    s.append('<text x="-4.4" y="7.1" font-size="1.05" fill="%s" text-anchor="end">per layer × 8 layers</text>' % INK)
    s.append('<polyline points="%g,%g -4,%g" fill="none" stroke="%s" stroke-width="0.06"/>'
             % (c - 0.6, 8.6, 9.2, MUTED))
    s.append('<text x="-4.4" y="9.55" font-size="1.05" fill="%s" text-anchor="end">steel blade</text>' % INK)
    s.append('</svg>')
    return "".join(s)


# ----------------------------------------------------------------------------------------------------------------
# Text
# ----------------------------------------------------------------------------------------------------------------
CSS = """
@page { size: A4; margin: 15mm 15mm 16mm 15mm;
  @bottom-left { content: "paraSustain build and user guide"; font: 7.5pt 'Segoe UI', sans-serif; color: #94a3b8; }
  @bottom-right { content: counter(page) " / " counter(pages); font: 7.5pt 'Segoe UI', sans-serif; color: #94a3b8; }
}
@page :first { @bottom-left { content: none; } @bottom-right { content: none; } }
* { box-sizing: border-box; }
html { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body { font-family: 'Segoe UI', Calibri, Arial, sans-serif; font-size: 9.4pt; line-height: 1.42; color: #1f2937;
       margin: 0; }
h1 { font-size: 19pt; font-weight: 650; color: #0f172a; margin: 0 0 3mm; padding-bottom: 1.5mm;
     border-bottom: 2px solid #0e7490; break-before: page; break-after: avoid; }
h1 .n { color: #0e7490; margin-right: 3mm; }
h2 { font-size: 12.2pt; font-weight: 650; color: #0e7490; margin: 5mm 0 1.5mm; break-after: avoid; }
h3 { font-size: 10pt; font-weight: 650; color: #0f172a; margin: 3.5mm 0 1mm; break-after: avoid; }
p { margin: 0 0 2mm; }
ul, ol { margin: 0 0 2mm; padding-left: 5.5mm; }
li { margin: 0 0 0.8mm; }
table { border-collapse: collapse; width: 100%; margin: 1mm 0 3mm; font-size: 8.7pt; break-inside: avoid; }
th { text-align: left; background: #f1f5f9; color: #0f172a; font-weight: 600; }
th, td { border: 0.6pt solid #cbd5e1; padding: 1.1mm 1.8mm; vertical-align: top; }
td.r, th.r { text-align: right; white-space: nowrap; }
tr.hl td { background: #ecfeff; font-weight: 600; }
code, .mono { font-family: Consolas, 'Cascadia Mono', monospace; font-size: 8.6pt; background: #f1f5f9;
              padding: 0 1mm; border-radius: 1mm; }
pre { font-family: Consolas, monospace; font-size: 8.4pt; background: #f8fafc; border: 0.6pt solid #e2e8f0;
      padding: 2mm 3mm; margin: 1mm 0 3mm; white-space: pre-wrap; break-inside: avoid; }
figure { margin: 2mm 0 4mm; break-inside: avoid; }
figcaption { font-size: 8.3pt; color: #64748b; margin-top: 1mm; }
svg.fig { width: 100%; height: auto; display: block; }
svg text { font-family: 'Segoe UI', Calibri, Arial, sans-serif; }
.t9 { font-size: 10px; } .t9b { font-size: 10px; font-weight: 600; } .t10 { font-size: 11px; }
.t10b { font-size: 11px; font-weight: 600; } .t12b { font-size: 14px; font-weight: 700; }
.t14b { font-size: 18px; font-weight: 700; } .mut { fill: #64748b; }
.note { border-left: 3px solid #0e7490; background: #f0f9fb; padding: 2mm 3mm; margin: 2mm 0 3mm;
        break-inside: avoid; }
.warn { border-left: 3px solid #c2410c; background: #fff7ed; padding: 2mm 3mm; margin: 2mm 0 3mm;
        break-inside: avoid; }
.note p:last-child, .warn p:last-child { margin-bottom: 0; }
.two { display: grid; grid-template-columns: 1fr 1fr; gap: 6mm; }
.keep { break-inside: avoid; }
.cover { height: 262mm; display: flex; flex-direction: column; }
.cover .kicker { color: #0e7490; font-weight: 600; letter-spacing: 0.3mm; font-size: 9.5pt; margin-top: 8mm; }
.cover .title { font-size: 40pt; font-weight: 700; color: #0f172a; margin: 1mm 0 0; line-height: 1.1; }
.cover .sub { font-size: 13pt; color: #334155; margin: 2mm 0 6mm; max-width: 150mm; line-height: 1.35; }
.cover img { width: 100%; border-radius: 2mm; margin-bottom: 6mm; }
.cover .foot { margin-top: auto; font-size: 8pt; color: #94a3b8; border-top: 0.6pt solid #e2e8f0;
               padding-top: 2mm; }
.toc { list-style: none; padding: 0; margin: 0; }
.toc li { padding: 1.1mm 0; border-bottom: 0.5pt solid #e2e8f0; }
.toc b { color: #0e7490; display: inline-block; width: 7mm; }
.spec td:first-child { width: 33%; color: #334155; }
.small { font-size: 8.3pt; color: #475569; }
"""


def table(head, rows, cls="", right=()):
    out = ['<table class="%s"><tr>' % cls]
    for i, h in enumerate(head):
        out.append('<th%s>%s</th>' % (' class="r"' if i in right else "", h))
    out.append("</tr>")
    for row in rows:
        hl = False
        if isinstance(row, tuple) and row and row[0] == "HL":
            hl, row = True, row[1:]
        out.append('<tr%s>' % (' class="hl"' if hl else ""))
        for i, c in enumerate(row):
            out.append('<td%s>%s</td>' % (' class="r"' if i in right else "", c))
        out.append("</tr>")
    out.append("</table>")
    return "".join(out)


def cover():
    img = ""
    if os.path.exists(RENDER):
        with open(RENDER, "rb") as fh:
            img = '<img src="data:image/png;base64,%s" alt="paraSustain board">' % base64.b64encode(
                fh.read()).decode()
    return """
<div class="cover">
  <div class="kicker">DIY GUITAR SUSTAINER · BOARD REV 1.1</div>
  <div class="title">paraSustain</div>
  <div class="sub">Build and user guide: how it works, wiring and powering it, flashing the firmware, and winding
  the driver coil.</div>
  %s
  <div class="two">
    <div>
      <h3 style="margin-top:0">What it is</h3>
      <p>paraSustain keeps a guitar note ringing for as long as you hold it. A small board in the control cavity
      listens to the bridge pickup, and a coil you wind yourself, fitted where the neck pickup was, pushes the string
      magnetically in time with its own vibration.</p>
      <p>It has three modes: <b>fundamental</b> (the note itself sustains), <b>harmonic</b> (an overtone blooms out
      of the note) and <b>mix</b>. The guitar's output stays passive: switched off or with a flat battery, the bridge
      pickup plays exactly as before.</p>
    </div>
    <div>
      <h3 style="margin-top:0">In this guide</h3>
      <ul class="toc">
        <li><b>1</b>How it works</li>
        <li><b>2</b>The board and its connectors</li>
        <li><b>3</b>Wiring it into the guitar</li>
        <li><b>4</b>Power</li>
        <li><b>5</b>Firmware: build, flash and tune</li>
        <li><b>6</b>The driver coil: dimensions, wire and winding</li>
        <li><b>7</b>Troubleshooting</li>
      </ul>
    </div>
  </div>
  <div class="foot">December 2026. Generated from the project files by <span class="mono">tools/make_guide.py</span>;
  the details behind it are in <span class="mono">docs/</span> (design.md, how-it-works.md, build-guide.md).
  Board: 67 × 40 mm, 4 layers, RP2040 + PCM1808 + MAX98357A.</div>
</div>
""" % img


def sec_how():
    return """
<h1><span class="n">1</span>How it works</h1>
<p>A guitar string rings only while something puts back the energy it loses. paraSustain hears the string through
the bridge pickup and turns that signal into a magnetic push from the driver coil at the neck end of the strings. The
push has the string's own frequency, so every cycle adds a little energy. It is the same effect as a loud amp feeding
back into the guitar, without the amp.</p>
<figure>%s<figcaption>Figure 1. The sustain loop. Everything between the ADC and the amp is digital, clocked from one
12.288 MHz oscillator.</figcaption></figure>
<p>Two things keep the loop under control instead of letting it howl:</p>
<ul>
<li><b>Automatic gain control (AGC)</b> holds the string at a set loudness. As the string grows the drive drops, and
as it fades the drive rises. The intensity knob sets that loudness.</li>
<li><b>Phase</b> decides which vibration gets fed. Driven in phase, the fundamental sustains. Driven inverted, the
fundamental is damped and an overtone takes over: one that moves in opposite directions at the bridge pickup and at
the driver is then pushed in step. That is harmonic mode. Mix mode feeds both.</li>
</ul>

<h2>The blocks on the board</h2>
%s
<figure>%s<figcaption>Figure 2. Power. The battery's negative lead runs through the output jack, so plugging in a
cable turns the board on.</figcaption></figure>

<h2>Inside the firmware</h2>
<p>For every sample, 48,000 times a second, the RP2040 runs this chain:</p>
<ol>
<li><b>Band limit.</b> DC block, a high-pass at 70 Hz and a low-pass at 2.5 kHz. This removes rumble, and stops the
driver feeding straight back into the pickup at high frequencies, which would squeal.</li>
<li><b>Mode shaping.</b> Fundamental: the signal as it is. Harmonic: inverted and high-passed at 300 Hz (+6 dB).
Mix: both together.</li>
<li><b>AGC.</b> Gain = target level ÷ string level. The intensity pot sets the target; the gain is capped at
40 dB and moves at 3 ms (attack) and 300 ms (release).</li>
<li><b>Noise gate.</b> Below −60 dBFS at the pickup the drive fades out, so a resting string is not driven into
hiss, and muting the strings stops the sustain.</li>
<li><b>Phase lead</b> at 560 Hz. It cancels the lag that the coil's inductance adds (section 6.8).</li>
<li><b>Soft limiter</b>, then <b>polarity</b> (+1 or −1), then out to the amp.</li>
</ol>
<p>Each of these numbers is a parameter you can change live over USB and save (section 5.6).</p>

<div class="note"><p><b>Why the guitar sound does not change.</b> The board only listens. It taps the bridge pickup
before the volume pot through about 2.7 MΩ, ten times lighter than a volume pot. With no battery, a 470 kΩ resistor
in front of the unpowered input keeps it from clipping loud peaks. The pickup's signal to the jack is the same wire
as before.</p></div>
""" % (svg_loop(), table(["Block", "Parts", "What it does"], [
        ("Power", "D1, U1, D2, U2",
         "9 V in. A switching regulator (U1) makes 5 V for the analog parts and the amp at about 90 % efficiency. A "
         "low-noise regulator (U2) makes 3.3 V for the digital parts, from the 5 V or from USB, whichever is higher. "
         "D1 protects against a battery connected backwards."),
        ("Input buffer", "U3 (TLV9062), R10–R13",
         "Listens to the bridge pickup without loading it, then scales the signal for the ADC. It clips at about "
         "±1.85 V, roughly a hot humbucker's peaks. A second channel (AUX) is spare."),
        ("ADC", "U4 (PCM1808), Y2",
         "Turns the pickup signal into 24-bit samples at 48 kHz. It also makes the audio clocks that the RP2040 and "
         "the amp follow. It is set up by its pins: there is no software configuration."),
        ("Brain", "U6 (RP2040), U7, Y1",
         "Runs the sustain processing on one core, and the switches, LED, battery monitor and USB console on the "
         "other. The firmware and your saved settings live in the 2 MB flash (U7)."),
        ("Driver amp", "U5 (MAX98357A), FB2, FB3",
         "A class-D amplifier with a digital input: it takes samples straight from the RP2040 and drives the coil from "
         "5 V. Ferrite beads and small capacitors keep its fast switching edges out of the guitar wiring."),
        ("Controls", "J4, RN1, RN2",
         "On/off switch, mode switch, intensity pot and a red/green LED, each line through a 330 Ω protection "
         "resistor. The same resistors set the LED current."),
        ("USB-C", "J6, U8",
         "Firmware updates and the tuning console. U8 protects the port from static. USB powers the digital side "
         "only."),
    ]), svg_power())


def sec_board():
    return """
<h1><span class="n">2</span>The board and its connectors</h1>
<figure>%s<figcaption>Figure 3. Top view to scale, from the routed board file. The square pad is pin 1 of each
connector. Four 3.2 mm (M3) holes sit 3.5 mm in from each edge; their centres are 60 × 33 mm apart. No copper
surrounds them.</figcaption></figure>
%s
<h3>Plugs for the headers</h3>
<p>J1 to J4 are JST-PH headers (2.0 mm pitch, through-hole). Their plugs are JST <b>PHR-2</b> (J1, J3),
<b>PHR-4</b> (J2) and <b>PHR-9</b> (J4) housings with <b>SPH-002T-P0.5S</b> crimp contacts. Ready-crimped JST-PH
leads save buying the crimp tool. If you would rather solder, you can deselect the headers at assembly and solder
wires straight into the holes.</p>
<h3>Buttons</h3>
<ul>
<li><b>SW2 BOOT</b>: hold it while the board powers up (or while tapping RESET) and the RP2040 starts its built-in
USB bootloader instead of the firmware. Used for the first firmware load (section 5.3).</li>
<li><b>SW1 RESET</b>: restarts the RP2040. Saved settings are kept.</li>
</ul>
<h3>No jumpers</h3>
<p>Nothing on the board needs setting. The ADC's mode (clock master, 48 kHz, I2S) and the amp's gain (9 dB) are
fixed in the circuit; everything else (polarity, filters, AGC, gate, LED brightness) is a firmware parameter set over
USB.</p>
""" % (svg_board(), table(["Ref", "Type", "Pins", "Connects to"], [
        ("<b>J1</b>", "JST-PH 2", "1 = +9 V, 2 = GND", "Battery + (red). Pin 2 goes to the output jack's sleeve; the "
         "battery's − goes to the jack's ring, not here."),
        ("<b>J2</b>", "JST-PH 4", "1 = GND, 2 = BR, 3 = AUX, 4 = GND", "Bridge pickup hot, tapped before the volume "
         "pot, and ground. AUX is an optional second input; leave it empty."),
        ("<b>J3</b>", "JST-PH 2", "1 = DRV+, 2 = DRV−", "The driver coil's two wires, either way round."),
        ("<b>J4</b>", "JST-PH 9", "1 GND, 2 ON/OFF, 3 MODE A, 4 MODE B, 5 LED G, 6 key, 7 POT, 8 LED R, 9 POT HI",
         "The controls (section 3). Pin 1 is the common return for every control and the coil cable's shield. Pin 6 "
         "stays empty."),
        ("<b>J5</b>", "3 pads, not fitted", "1 SWCLK, 2 SWDIO, 3 GND", "Hardware debugger (for example a Raspberry Pi "
         "Debug Probe). Not needed for normal use."),
        ("<b>J6</b>", "USB-C", "", "Computer: firmware updates and the tuning console."),
    ]))


def sec_wiring():
    return """
<h1><span class="n">3</span>Wiring it into the guitar</h1>
<p>The plan assumes a two-humbucker guitar (Les Paul or SG style). The driver coil takes the neck pickup's place, the
neck pickup's controls become the sustainer's controls, and the output jack becomes a stereo jack that switches the
battery. The bridge pickup's path to the output does not change.</p>
<figure>%s<figcaption>Figure 4. Complete wiring. Connector pins are drawn on the side of the board their wires leave
from. The red LED wire jumps over the pot wiper wire: they are not connected there. Black dots are joints.
</figcaption></figure>
<h2>What you need</h2>
<div class="two">
<ul>
<li>Stereo (TRS) output jack, to replace the mono one</li>
<li>9 V battery and snap lead</li>
<li>10–50 kΩ <b>linear</b> (B) pot for intensity</li>
<li>On/off: a mini toggle (SPST), or a push-pull pot in the neck tone position</li>
<li>Bi-colour LED, red/green, 3-lead, common cathode (3 or 5 mm)</li>
</ul>
<ul>
<li>About 40 cm of 2-core shielded cable for the coil (thin microphone cable is fine)</li>
<li>Hook-up wire (24–26 AWG) for the controls</li>
<li>JST-PH plugs or ready-crimped leads (section 2)</li>
<li>Four nylon M3 standoffs, at least 5 mm tall, and screws</li>
<li>Kapton tape or a heat-shrink sleeve to insulate the board's underside</li>
</ul>
</div>
""" % svg_wiring()


def sec_wiring2():
    return """
<h2>Step by step</h2>
<ol>
<li><b>Take out the neck pickup.</b> Unsolder its leads from the toggle switch and the neck volume pot. Its cavity and
ring will hold the driver coil (section 6).</li>
<li><b>Output jack.</b> Fit a stereo (TRS) jack. Tip: the guitar signal, as before. Sleeve: guitar ground, as before,
plus a wire to <b>J1 pin 2</b>. Ring: the battery's black (−) lead.</li>
<li><b>Battery.</b> Red (+) lead to <b>J1 pin 1</b>. The black (−) lead goes to the jack's ring only. The board is now
powered whenever a mono cable is plugged in, because the plug's sleeve bridges ring and sleeve.</li>
<li><b>Pickup tap.</b> At the bridge volume pot's input lug (where the bridge pickup's hot wire arrives), add a wire
to <b>J2 pin 2</b>. Connect <b>J2 pin 1</b> to the guitar ground, for example the back of that pot. A thin shielded
wire works well: core to pin 2, shield as the ground.</li>
<li><b>Guitar output.</b> With no neck pickup, the toggle switch has nothing to select. Wire the bridge
volume/tone output straight to the jack tip.</li>
<li><b>Mode switch.</b> Reuse the 3-way toggle: its common to <b>J4 pin 1</b>, its rhythm contact to <b>pin 3</b>
(MODE A), its treble contact to <b>pin 4</b> (MODE B). Rhythm = fundamental, middle = mix, treble = harmonic.</li>
<li><b>Intensity.</b> Replace the neck volume pot with a 10–50 kΩ linear pot: top lug (full intensity) to
<b>pin 9</b>, wiper to <b>pin 7</b>, bottom lug to <b>pin 1</b>. The firmware applies its own curve, so the pot must
be linear. A stock 500 kΩ audio-taper pot reads badly on the RP2040's ADC.</li>
<li><b>On/off.</b> Between <b>pin 2</b> and <b>pin 1</b>, closed = on. A push-pull pot in the neck tone position or a
mini toggle both work.</li>
<li><b>LED.</b> Cathode to <b>pin 1</b>, green anode to <b>pin 5</b>, red anode to <b>pin 8</b>. The current-limiting
resistors are on the board.</li>
<li><b>Coil cable.</b> Twisted, shielded 2-core cable from the neck cavity to the control cavity. Cores to <b>J3 pins
1 and 2</b>, either way round. Shield to <b>J4 pin 1</b> at the board only; cut it back and insulate it at the
coil.</li>
</ol>
%s
<div class="warn"><p><b>Never connect either coil wire to ground</b>, the coil's metal parts, or the cable shield. The
amp drives both wires; a grounded wire shorts its output.</p></div>

<h2>Mounting the board</h2>
<ul>
<li>Check the 67 × 40 mm board against the control cavity with the pots in place before you drill anything.</li>
<li>Screw it down on <b>nylon standoffs at least 5 mm tall</b>: the connector pins stick out about 2 mm underneath.
Mark the holes with the bare board in place, then pilot-drill (2 mm for #4 wood screws).</li>
<li>Insulate the underside with Kapton tape or a heat-shrink sleeve: control cavities often have conductive paint or
foil.</li>
<li>Keep the coil cable away from the jack wiring where you can: it carries the class-D drive.</li>
<li>Leave the USB-C port reachable with the cavity cover off. You need it for tuning and updates.</li>
</ul>
""" % table(["MODE A (pin 3)", "MODE B (pin 4)", "Mode", "LED"], [
        ("closed", "open", "Fundamental", "green"),
        ("open", "closed", "Harmonic", "red"),
        ("both closed or both open", "", "Mix", "amber"),
    ])


def sec_power():
    return """
<h1><span class="n">4</span>Power</h1>
<p>The board runs from one 9 V battery. The battery's negative lead is switched by the output jack, the same way as
guitars with active pickups: <b>plugging in a cable switches the board on, unplugging switches it off</b>. The on/off
switch on the guitar only starts and stops the sustain.</p>
%s
<h2>Current and battery life</h2>
%s
<p class="small">These are design estimates. Measure yours at the first power-up (section 5.5): far more than this
means a fault.</p>
<div class="note"><p><b>Unplug the cable when you stop playing.</b> Switched off but plugged in, the board still draws
about 16 mA, which empties a battery in about a day and a half.</p></div>
<h2>Low battery</h2>
<ul>
<li>Below <b>7.0 V</b> the LED blinks: change the battery soon.</li>
<li>Below <b>6.0 V</b> the drive stops, so a dying battery cannot brown out the board mid-note. It starts again
above 6.3 V. Switched on but not driving, the LED gives a short red flash each second.</li>
<li>A flat battery never silences the guitar: the output is passive.</li>
</ul>
<h2>Supply limits</h2>
<ul>
<li>A battery connected backwards is blocked by D1: nothing is damaged, nothing runs.</li>
<li>Use 9 V. Rechargeable 9 V batteries (NiMH or Li-ion) work. On the bench, any 9–12 V DC supply works when you
connect + to J1 pin 1 and − to J1 pin 2 directly; do not exceed 12 V (the battery-sense input runs out of range around
13 V).</li>
<li>USB and battery can be connected at the same time.</li>
</ul>
""" % (table(["Power source", "What runs", "Use it for"], [
        ("9 V battery, cable in the jack", "Everything", "Playing"),
        ("USB-C only", "The digital side only: RP2040, flash, console. No 5 V, so no input buffer, no ADC analog "
         "side and no amp.", "Loading firmware and changing settings"),
        ("Battery and USB together", "Everything. The 3.3 V regulator takes whichever of 5 V and USB is higher.",
         "Tuning on the instrument"),
        ("9 V bench supply, limited to 150 mA", "Everything", "The first power-up"),
    ]), table(["State", "Current from 9 V", "Life on a 9 V alkaline (≈550 mAh)"], [
        ("Cable unplugged", "0", "Shelf life"),
        ("Plugged in, sustainer switched off", "≈16 mA", "≈30 h"),
        ("Sustaining", "≈55–65 mA", "≈8–10 h"),
    ], right=(1,)))


def sec_firmware():
    return """
<h1><span class="n">5</span>Firmware: build, flash and tune</h1>
<div class="warn"><p><b>Status: the firmware has never been compiled.</b> It was written on a PC without an ARM
toolchain. Its signal processing and its I2S PIO programs pass model tests in Python
(<span class="mono">firmware/test/</span>), but the C code has not been through a compiler. If the first build reports
errors, expect small slips in C or in SDK function signatures.</p></div>

<h2>5.1 Build it</h2>
<p><b>Easiest on Windows: the Raspberry Pi Pico extension for VS Code.</b></p>
<ol>
<li>Install VS Code, then the <b>Raspberry Pi Pico</b> extension. On first use it downloads the Pico SDK, the ARM
compiler, CMake, Ninja, picotool and pioasm (about 1 GB).</li>
<li>In the Pico panel choose <b>Import Project</b> and pick the <span class="mono">firmware</span> folder. Select SDK
<b>2.1.1</b> (or a newer 2.x) and board <b>pico</b>: this board uses the Pico's flash chip and crystal.</li>
<li>Run <b>Compile Project</b>. The result is <span class="mono">firmware/build/parasustain.uf2</span>.</li>
</ol>
<p><b>Command line</b> (with the Pico SDK and an <span class="mono">arm-none-eabi</span> toolchain already
installed):</p>
<pre>cmake -S firmware -B firmware/build -G Ninja -DPICO_SDK_PATH=C:/path/to/pico-sdk
cmake --build firmware/build</pre>
<p class="small">This route also needs <span class="mono">pioasm</span> and <span class="mono">picotool</span> for the
PC: either prebuilt ones on the PATH (Raspberry Pi's pico-sdk-tools releases), or a native C++ compiler so the SDK can
build them. <span class="mono">-DPICO_SDK_FETCH_FROM_GIT=ON</span> instead of PICO_SDK_PATH downloads the SDK.</p>

<h2>5.2 What you need to flash</h2>
<p>A USB-C cable that carries data (some are charge-only) and a computer. No battery is needed: USB powers the
digital side. The bootloader lives in the RP2040's ROM, so it is always there, whatever state the firmware is
in.</p>

<h2>5.3 Load the firmware the first time</h2>
<figure>%s</figure>
<ol>
<li>Hold the <b>BOOT</b> button (SW2) on the board.</li>
<li>Plug in the USB-C cable, then let go of BOOT. If the cable is already plugged in: hold BOOT, press and release
<b>RESET</b> (SW1), then let go of BOOT.</li>
<li>A USB drive called <b>RPI-RP2</b> appears on the computer.</li>
<li>Copy <span class="mono">parasustain.uf2</span> onto it. The drive disappears by itself and the board restarts
running the firmware. Windows may say the drive was removed unexpectedly: that is normal.</li>
</ol>

<h2>5.4 Later updates</h2>
<ul>
<li>Type <span class="mono">bootsel</span> in the console (section 5.5), or open the board's COM port at
<b>1200 baud</b>. Either one restarts the board into the RPI-RP2 drive without touching the buttons. Then copy the new
.uf2 as above.</li>
<li>Your saved settings are kept: they live in the last 4 KB of the flash, which a firmware .uf2 does not
overwrite.</li>
<li>If a firmware ever hangs, the BOOT button method in 5.3 always works.</li>
<li>With a hardware debugger (for example a Raspberry Pi Debug Probe) you can also load and debug through the J5 SWD
pads; they are not fitted with a header.</li>
</ul>
""" % svg_flash()


def sec_console():
    return """
<h2>5.5 The console and the first power-up</h2>
<p>Plug in USB-C and open the board's COM port in any serial terminal: PuTTY (connection type Serial, the COM port
shown in Device Manager under "Ports"), the VS Code Serial Monitor, or the Arduino Serial Monitor. Any speed works
except 1200 baud, which restarts the board into the bootloader. The board greets you with
<span class="mono">paraSustain v1.1</span>. Type <span class="mono">help</span>.</p>
%s
<h3>Bench check, before it goes in the guitar</h3>
<ol>
<li><b>USB only.</b> <span class="mono">status</span> shows a battery reading near 0 mV. It should show
<span class="mono">audio clocks ok at 48.0 kHz</span>. If it shows <span class="mono">MISSING</span>, check again in
step 2 with the battery connected (the ADC's datasheet does not say whether it clocks without its 5 V).
<span class="mono">WRONG RATE</span> (24 or 32 kHz) means U4's pins 10 or 11 are not soldered, or Y2 is not
12.288 MHz. Switched on, the LED gives the short red flash: there is no 5 V for the amp yet.</li>
<li><b>9 V battery.</b> Use a fresh battery, or a bench supply limited to 150 mA, with a meter in series. Expect about
16 mA switched off and 55–65 mA while sustaining. Much more: stop and look for a solder fault. The battery should
read 8.5–9.5 V in <span class="mono">status</span>.</li>
<li><b>Driver.</b> Connect the coil and a pickup (any guitar into J2 through a jack lead works). Switch on, turn the
intensity up and play. <span class="mono">status</span> shows the pickup level and the AGC gain moving; hard
picking reads about −25 to −10 dBFS.</li>
</ol>

<h2>5.6 Setting it up in the guitar</h2>
<ol>
<li><b>Polarity first.</b> Switch on, intensity at about ¾, type <span class="mono">polarity test</span>. When asked,
mute the strings, then pick the open low E hard and let it ring. It asks twice: it drives with +1, then −1, measures
how fast the note decays each time and keeps the slower one. Type <span class="mono">save</span>. If it reports no
clear difference, raise the intensity, check the coil connection and repeat.</li>
<li><b>Phase lead.</b> If you measured the coil's inductance, <span class="mono">set lead_hz</span> to R ÷ (2π L)
(section 6.8). Otherwise keep 560.</li>
<li><b>Squeal or howl</b> that does not follow the strings: the driver is feeding straight into the pickup.
<span class="mono">set lpf_hz 1800</span>, then lower in steps; lower <span class="mono">target_db</span>; check that
the coil cable is twisted, shielded, and grounded at the board end only.</li>
<li><b>Weak sustain on the high strings:</b> lower <span class="mono">lead_hz</span> in steps of 50–100, down to about
360, or use mix mode. Raising it makes things worse.</li>
<li><b>Notes bloom too slowly or too fast:</b> <span class="mono">gain_max_db</span> and
<span class="mono">release_ms</span>. <b>Hiss driven between notes:</b> raise <span class="mono">gate_db</span>, for
example to −50.</li>
<li>When it feels right, <span class="mono">save</span>.</li>
</ol>
<h3 style="break-before: page">All parameters</h3>
<p>Saved parameters live in the last sector of the flash, so a firmware update keeps them.</p>
%s
<h3>LED</h3>
%s
""" % (table(["Command", "What it does"], [
        ("<code>help</code>", "List the commands"),
        ("<code>get</code> / <code>get name</code>", "Show all parameters, or one, with its range and meaning"),
        ("<code>set name value</code>", "Change a parameter live (whole numbers)"),
        ("<code>save</code> / <code>load</code> / <code>defaults</code>",
         "Keep the parameters in flash / go back to the saved ones / factory values (not kept until save)"),
        ("<code>status</code>", "Switch, mode, intensity, battery, audio clocks, pickup level, gate, AGC gain, DSP "
         "load"),
        ("<code>polarity</code> / <code>polarity test</code>", "Show the drive polarity / find it by plucking twice"),
        ("<code>bootsel</code>", "Restart into the USB bootloader for a firmware update"),
    ]), table(["Parameter", "Default", "Range", "Meaning"], [
        ("<code>polarity</code>", "1", "1 or −1", "Drive polarity. Use <code>polarity test</code>."),
        ("<code>mode_override</code>", "−1", "−1..2", "−1 follows the switch; 0 fundamental, 1 mix, 2 harmonic"),
        ("<code>hpf_hz</code>", "70", "20..300", "Band-limit high-pass"),
        ("<code>lpf_hz</code>", "2500", "800..8000", "Band-limit low-pass. Lower it if the guitar squeals."),
        ("<code>harm_hz</code>", "300", "100..2000", "Where harmonic and mix modes start their emphasis"),
        ("<code>lead_hz</code>", "560", "0..2000", "Phase-lead zero = coil R ÷ (2π L); 0 turns it off"),
        ("<code>attack_ms</code>", "3", "1..50", "AGC attack"),
        ("<code>release_ms</code>", "300", "20..3000", "AGC release"),
        ("<code>gate_db</code>", "−60", "−90..−20", "Noise-gate threshold at the pickup (dBFS)"),
        ("<code>target_db</code>", "−12", "−40..0", "Drive level at full intensity (dBFS)"),
        ("<code>gain_max_db</code>", "40", "0..42", "AGC gain ceiling"),
        ("<code>limit_db</code>", "−1", "−20..0", "Soft-limiter ceiling (dBFS)"),
        ("<code>led_pct</code>", "40", "0..100", "LED brightness"),
    ], right=(1,)), table(["LED", "Meaning"], [
        ("Off", "Switched off"),
        ("Green / amber / red", "Fundamental / mix / harmonic mode"),
        ("Blinking", "Battery below 7.0 V"),
        ("Short red flash each second", "Switched on but not driving: battery under 6.0 V, USB power only, or no audio "
         "clocks. <code>status</code> says which."),
    ]))


def sec_coil():
    spec = table(["Part", "Specification"], [
        ("Core", "Mild-steel blade <b>52 × 3 × 10 mm</b> (length × thickness × height): a 52 mm piece of 10 × 3 mm "
         "flat bar. It reaches through both bobbin flanges."),
        ("Bias magnet", "Two neodymium bars <b>20 × 5 × 2 mm</b> (N35 or stronger), magnetised through the 2 mm, glued "
         "under the blade with the <b>same pole up</b>."),
        ("Bobbin", "Tube around the blade with a <b>0.5 mm</b> wall (hole %s × %s mm), two flanges <b>70 × 12 × 1 mm"
         "</b>, <b>8 mm</b> of winding height between them." % (f1(BLADE[0] + 2 * CLEARANCE),
                                                               f1(BLADE[1] + 2 * CLEARANCE))),
        ("Wire", "<b>0.28 mm</b> enamelled copper (magnet wire), 29 AWG. Overall diameter with enamel ≈0.31 mm."),
        ("Turns", "<b>%d</b>: %d turns per layer × %d layers, about %s mm deep each side"
         % (TURNS, C["per_layer"], C["layers"], num(C["depth"], 1))),
        ("Wire length", "≈%s m in the coil (mean turn ≈%d mm). Buy at least 30 m: a 50 g reel of 0.28 mm holds "
         "about 90 m. The winding weighs about %d g." % (num(C["length"]), round(C["mean"]), round(C["mass"]))),
        ("DC resistance", "<b>≈%s Ω</b> at 20 °C (≈%s Ω warm, 40 °C). Accept <b>6.5–7.3 Ω</b>."
         % (num(C["r20"]), num(C["r40"]))),
        ("Inductance", "≈%s mH, estimated %s–%s mH with the steel blade. Measure it if you can." % (
            f1(L_TYP * 1e3), f1(L_LO * 1e3), f1(L_HI * 1e3))),
        ("Finished size", "≈%d × %d mm winding on a 70 × 12 mm bobbin; about %s mm tall with magnets and base plate"
         % (round(COIL_OUT_L), round(COIL_OUT_W), f1(BLADE[2] + MAGNET[2] + BASE[2]))),
        ("Lead", "2-core shielded cable, twisted, to the control cavity. Shield connected at the board only."),
    ], cls="spec")
    return """
<h1><span class="n">6</span>The driver coil</h1>
<p>The driver takes the neck pickup's place. It is an electromagnet that pushes the strings at their own frequency,
built from three parts: a <b>steel blade</b> that carries the field up to the strings, a <b>bias magnet</b> under the
blade, and the <b>winding</b>.</p>
%s
<figure>%s<figcaption>Figure 5. Top and front views, to scale, dimensions in mm.</figcaption></figure>
<div class="warn"><p><b>The bias magnet is not optional.</b> The pull on a steel string follows the <i>square</i> of
the field. With the coil alone, each cycle of current pulls the string twice, so it is driven at double its
frequency and does not sustain. With a steady magnet field B<sub>0</sub> under the coil's field b, the pull goes as
(B<sub>0</sub> + b)<sup>2</sup> = B<sub>0</sub><sup>2</sup> + 2B<sub>0</sub>b + b<sup>2</sup>: the 2B<sub>0</sub>b
term follows the current at the string's own frequency. Which pole faces up does not matter; the firmware's polarity
test absorbs it. But <b>both magnets must have the same pole up</b>, or they cancel.</p></div>
""" % (spec, svg_coil_views())


def sec_coil2():
    return """
<figure>%s<figcaption>Figure 6. Cross-section across the blade, enlarged (mm). Each circle is one turn of 0.28 mm wire:
25 per layer, 8 layers on each side of the blade.</figcaption></figure>

<h2>6.3 Materials and tools</h2>
<div class="two">
<ul>
<li>0.28 mm (29 AWG) enamelled copper wire, at least 30 m. Solderable polyurethane enamel saves scraping.</li>
<li>10 × 3 mm mild-steel flat bar (52 mm needed). Not stainless: most stainless is barely magnetic.</li>
<li>Two NdFeB bar magnets, 20 × 5 × 2 mm, magnetised through the thickness</li>
<li>Bobbin: 3D-printed in PETG or ABS (not PLA, which softens below wax-potting temperature), or cut from 1 mm FR-4
or plastic sheet</li>
<li>Base plate, 70 × 38 × 1.5 mm, FR-4 or plastic (use the old humbucker's base plate as a template for the mounting
ears)</li>
</ul>
<ul>
<li>Thin Kapton or polyimide tape</li>
<li>Paraffin wax (with some beeswax) or thin epoxy, for potting</li>
<li>Epoxy or cyanoacrylate glue</li>
<li>A scrap of perfboard with two pads, as a solder anchor for the leads</li>
<li>Hacksaw and file, soldering iron, multimeter with a 200 Ω range</li>
<li>Optional: an LCR meter, to measure the inductance</li>
</ul>
</div>

<h2>6.4 Building it, step by step</h2>
<ol>
<li><b>Blade.</b> Cut 52 mm of 10 × 3 mm flat bar. File the ends square and deburr every edge: a sharp edge cuts
the enamel of the first layer.</li>
<li><b>Bobbin.</b> Print it (or glue it up) around a %s × %s mm hole with a 0.5 mm wall and 70 × 12 × 1 mm flanges,
8 mm apart. File a small notch in one flange next to the wall for the start lead. Slide the blade in: its top must be
flush with the top flange, its bottom flush with the bottom flange.</li>
<li><b>Start lead.</b> Leave 15 cm of wire, pass it out through the notch and tape it to the outside of the flange.</li>
<li><b>Wind 200 turns.</b> 25 turns side by side across the 8 mm, then 25 back over them, and so on: 8 layers.
Keep the wire tight and the turns touching; do not let turns cross. Put a thin layer of tape over every second layer.
Count the turns. By hand 200 turns take about ten minutes; with a hand drill, stick the bottom flange to a jar lid with
double-sided tape, put a bolt through the lid's centre, chuck it and turn slowly.</li>
<li><b>Finish lead.</b> Leave 15 cm, tape the end turn down, and wrap the outside of the winding with one layer of
tape.</li>
<li><b>Check</b> the resistance between the two leads (section 6.5). It should read <b>6.5–7.3 Ω</b>. If you lost
count, the resistance tells you the turns: about %s Ω per turn.</li>
<li><b>Pot the coil.</b> Melt paraffin wax (with about 20 %% beeswax) at 65–70 °C in a double boiler, never over a
flame. Submerge the coil until the bubbles stop (10–15 minutes), lift it out, drain it and let it cool. Thin epoxy or
coil varnish also works. A potted coil cannot vibrate or buzz.</li>
<li><b>Magnets.</b> Find the pole that faces up on both magnets: placed side by side, two magnets with the same face up
push each other apart. Glue both under the blade, same pole up, centred along it.</li>
<li><b>Base plate.</b> Glue the bobbin (with its magnets) to the base plate, centred, the blade across the strings'
direction. Glue the perfboard anchor next to it.</li>
<li><b>Leads.</b> Strip the enamel off the lead ends (solderable enamel strips in a blob of solder with the iron at
380–400 °C; otherwise scrape it off). Solder each lead to a pad of the anchor, and the cable's two cores to the same
pads. Glue the fine wires down so they cannot flex. Cut back the shield at this end and cover it with heat-shrink.</li>
</ol>
""" % (svg_coil_section(), f1(BLADE[0] + 2 * CLEARANCE), f1(BLADE[1] + 2 * CLEARANCE), num(C["r_turn"], 3))


def sec_coil3():
    g_rows = []
    for g in GAUGES:
        if g["d"] == 0.28:
            verdict, r200 = "<b>Use this</b>", "%s Ω" % num(C["r20"])
        elif g["d"] == 0.25:
            verdict, r200 = "Works: wind the same 200 turns", "%s Ω" % num(g["r200"])
        elif g["d"] < 0.25:
            verdict, r200 = "No: too much resistance for a 5 V amp", "—"
        else:
            verdict, r200 = "No: at the amp's 4 Ω limit, drains the battery", "—"
        row = ("%s mm (%d AWG)" % (num(g["d"], 2), g["awg"]), "%d" % g["n_fit"], "%s Ω" % num(g["r_fit"]),
               num(g["at_1w"]), "%s V" % num(g["v_1w"]), r200, verdict)
        g_rows.append(("HL",) + row if g["d"] == 0.28 else row)
    imp_rows = [("%s %s" % (n, "(%d Hz)" % round(f)) if n else "%d Hz" % round(f), "%s Ω" % num(z), "%d°" % round(ph),
                 "%d mA" % round(i)) for n, f, z, ph, i in IMPEDANCE]
    return """
<h2>6.5 Checks</h2>
%s

<h2>6.6 Fitting it in the guitar</h2>
<ul>
<li>Mount the base plate in the neck pickup ring with the stock height screws and springs, blade across the strings
and centred under them.</li>
<li>Set the height so the top of the blade is about <b>2 mm (treble side) to 2.5 mm (bass side)</b> below the
strings while you hold them down at the last fret, like a pickup. The push falls off quickly with distance, so closer
is stronger, but the strings must never touch it.</li>
<li>The bias magnets also pull on the strings, like a pickup set too high. If sustained low notes sound warbly or
out of tune, lower the driver a little.</li>
<li>No metal cover over the top: a conductive cover eats the drive at higher frequencies. Tape or a plastic cover is
fine.</li>
<li>Run the shielded cable through the neck pickup's channel to the control cavity and into J3 (section 3).</li>
</ul>

<h2>6.7 If you cannot get 0.28 mm wire</h2>
<p>The table shows what fits this bobbin (8 mm high, up to 3 mm of winding each side) for other common sizes. The
middle columns estimate a completely full bobbin, 3 mm deep with typical hand-wound packing; the second-last column
is for the recommended 200 turns, which neat layers fit in about 2.5 mm.</p>
%s
<p class="small">For a different bobbin (for example an old humbucker bobbin): pick the wire so a full bobbin reads
6–8 Ω. Turns that fit N ≈ 0.8 × h × b ÷ d<sup>2</sup> (h winding height, b depth per side, d enamelled diameter);
resistance R = 0.0172 × N × ℓ ÷ (π d<sub>bare</sub><sup>2</sup> ÷ 4), with ℓ the mean turn length in metres and
diameters in mm. Never go below about 5 Ω cold.</p>

<h2>6.8 How the numbers were worked out</h2>
<h3>Force comes from ampere-turns, and the wire size drops out</h3>
<p>The push on the string is proportional to the coil current I times the number of turns N. For a given power P, more
turns of thinner wire raise the resistance, and the current falls by the same factor. Worked through:</p>
<p style="text-align:center; font-size:10.5pt">N × I = √( P × k × A ÷ (ρ × ℓ) )</p>
<p>where A is the winding area, k the copper fill (about 0.5 for neat hand winding), ρ copper's resistivity and ℓ the
mean turn length. The wire gauge is not in it: the table in 6.7 shows about 75 ampere-turns per watt for every
size. Only a bigger winding area buys more push per watt (twice the area, about 1.4 times the push). So the gauge is
chosen to suit the amplifier: the MAX98357A runs from 5 V, so it is voltage-limited and its minimum load is 4 Ω.
6–8 Ω balances drive against battery life, and 0.28 mm wire fills this bobbin at about %s Ω.</p>
<h3>Wire length and resistance</h3>
<p>The tube around the blade is %s × %s mm. One turn grows from about %d mm (first layer) to %d mm (last layer),
%d mm on average. %d turns × %s m = %s m. Copper area π × 0.28<sup>2</sup> ÷ 4 = %s mm<sup>2</sup>, so
R = 0.0172 × %s ÷ %s = <b>%s Ω</b>. Copper gains 0.39 %% per °C, so it reads about %s Ω warm.</p>
<h3>Inductance (an estimate, not a measurement)</h3>
<p>Without the core, the winding's rectangular shape gives about 20 nH per turn<sup>2</sup>, so 200<sup>2</sup> ×
20 nH ≈ 0.8 mH. The steel blade raises this, but it is short along the coil's axis compared with its length, so it
acts with an effective permeability of only about 4–7, and it fills under half the coil's area: L ≈ %s–%s mH. The
bias magnets saturate the steel slightly, which pulls the real value toward the low end.</p>
<h3>What the inductance does, and the phase lead</h3>
<p>Above R ÷ (2π L), about 420–640 Hz, the coil's reactance takes over: the current lags the drive voltage and falls
with frequency. With R = %s Ω and L = %s mH:</p>
%s
<p>The firmware's phase-lead filter cancels most of that lag; its zero belongs at R ÷ (2π L). The default
<code>lead_hz</code> = 560 fits a coil of about 6.8 Ω and 1.9 mH. If you measure yours, set it to R ÷ (2π L): for
example %s Ω and %s mH give about %d Hz.</p>
<h3>Current, push and battery drain</h3>
<p>Sustaining typically needs only 0.05–0.15 W in the coil: %d–%d mA, or %d–%d ampere-turns. Before clipping the amp
can put about %d V rms across the coil, about %d ampere-turns on the low strings, so there is plenty of headroom. Each
0.1 W in the coil costs about 15 mA from the battery, after the regulator's and the amp's losses.</p>
""" % (table(["Check", "Expect", "If not"], [
        ("Resistance between the two leads", "6.5–7.3 Ω (meter on 200 Ω; subtract the probe leads' own reading)",
         "Below 6 Ω: shorted turns or too few turns. Open: a broken lead."),
        ("Resistance from either lead to the blade", "Open (no reading on the highest range)",
         "Any reading: the winding touches the blade. Rewind; it would short the amp."),
        ("Inductance at 1 kHz (LCR meter, optional)", "≈1.7–2.6 mH", "Note it anyway: it sets lead_hz."),
    ]), table(["Wire", "Turns, full", "R, full", "N·I at 1 W", "V for 1 W", "R, 200 turns", "Verdict"], g_rows,
              right=(1, 2, 3, 4, 5)),
       num(C["r20"]), f1(TUBE_L), f1(TUBE_W), round(C["first"]), round(C["last"]), round(C["mean"]), TURNS,
       num(C["mean"] / 1000, 3), num(C["length"]), num(C["area"], 4), num(C["length"]), num(C["area"], 4),
       num(C["r20"]), num(C["r40"]), f1(L_LO * 1e3), f1(L_HI * 1e3), num(C["r20"]), f1(L_TYP * 1e3),
       table(["Note", "Coil impedance", "Current lag", "Current at 1 V rms"], imp_rows, right=(1, 2, 3)),
       num(C["r20"]), f1(L_TYP * 1e3), int(round(round(C["r20"], 1) / (2 * math.pi * L_TYP), -1)),
       round(1000 * math.sqrt(0.05 / C["r20"])), round(1000 * math.sqrt(0.15 / C["r20"])), round(at_for_power(0.05)),
       round(at_for_power(0.15)), AMP_VRMS, round(TURNS * AMP_VRMS / C["r20"] / 5) * 5)


def sec_trouble():
    return """
<h1><span class="n">7</span>Troubleshooting</h1>
%s
<h2>Where to find more</h2>
<ul>
<li><span class="mono">docs/how-it-works.md</span>: the circuit block by block, part by part.</li>
<li><span class="mono">docs/build-guide.md</span>: ordering the boards at JLCPCB, the placement check, and the loop
delay.</li>
<li><span class="mono">docs/design.md</span>: the design decisions and the risks that are still open.</li>
<li><span class="mono">hardware/fab/paraSustain-schematic.pdf</span>: the schematic.</li>
</ul>
""" % table(["Symptom", "Likely cause", "What to do"], [
        ("Nothing at all, LED dark", "No cable in the output jack (it switches the battery), flat or reversed battery, "
         "or the on/off switch is off", "Plug in a cable, check the battery and the J1 wiring"),
        ("Short red flash each second, no sustain", "No 5 V (USB only), battery under 6.0 V, or no audio clocks",
         "<code>status</code> says which"),
        ("Sustainer makes notes die faster", "Wrong drive polarity", "<code>polarity test</code>, then "
         "<code>save</code>"),
        ("No effect, or very weak", "Driver too far from the strings, bias magnets missing, coil not connected, or "
         "intensity low", "Check the coil height (6.6), the coil's resistance at the J3 plug, and the magnets"),
        ("A buzz at twice the note, no sustain", "No bias field: magnets missing or fitted with opposite poles up",
         "Fit both magnets with the same pole up (6.4, step 8)"),
        ("Squeal or howl that does not follow the strings", "The driver feeds straight into the bridge pickup",
         "Lower <code>lpf_hz</code> and <code>target_db</code>; check the coil cable's shield (board end only)"),
        ("Low notes warble or sound out of tune", "Bias magnets pulling on the strings", "Lower the driver"),
        ("High notes sustain weakly", "Phase lag at high frequencies", "Lower <code>lead_hz</code> in steps, or use "
         "mix mode"),
        ("Whine in the guitar output", "Class-D switching coupling into the guitar wiring",
         "Move the coil cable away from the jack wiring; check the shield is grounded at the board only"),
        ("Battery empties within days", "Cable left plugged in (16 mA while switched off)", "Unplug after playing"),
        ("No RPI-RP2 drive", "BOOT not held while powering up, or a charge-only cable", "Hold BOOT before plugging "
         "in; try another cable"),
        ("No COM port after flashing", "The firmware is not running (for example a failed build)",
         "Re-flash with the BOOT button; check the build output"),
    ])


def build_html():
    body = "".join([cover(), sec_how(), sec_board(), sec_wiring(), sec_wiring2(), sec_power(), sec_firmware(),
                    sec_console(), sec_coil(), sec_coil2(), sec_coil3(), sec_trouble()])
    return ('<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>paraSustain build and user guide'
            '</title><style>%s</style></head><body>%s</body></html>' % (CSS, body))


def print_pdf(html_path, pdf_path):
    browser = next((b for b in BROWSERS if os.path.exists(b)), None)
    if not browser:
        sys.exit("Microsoft Edge or Google Chrome is needed to print the PDF")
    profile = tempfile.mkdtemp(prefix="guide-profile-")
    try:
        subprocess.run([browser, "--headless=new", "--disable-gpu", "--no-first-run", "--no-pdf-header-footer",
                        "--user-data-dir=" + profile, "--print-to-pdf=" + pdf_path,
                        "file:///" + html_path.replace("\\", "/")], check=True, timeout=120,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    finally:
        shutil.rmtree(profile, ignore_errors=True)


def main():
    out_dir = tempfile.mkdtemp(prefix="paraSustain-guide-")
    html_path = os.path.join(out_dir, "paraSustain-guide.html")
    with open(html_path, "w", encoding="utf-8") as fh:
        fh.write(build_html())
    if os.path.exists(OUT_PDF):
        os.remove(OUT_PDF)
    print_pdf(html_path, OUT_PDF)
    if not os.path.exists(OUT_PDF):
        sys.exit("the browser did not write the PDF")
    data = open(OUT_PDF, "rb").read()
    print("wrote %s (%d kB, about %d pages); html kept at %s" % (
        OUT_PDF, len(data) // 1024, data.count(b"/Type /Page") - data.count(b"/Type /Pages"), html_path))


if __name__ == "__main__":
    main()
