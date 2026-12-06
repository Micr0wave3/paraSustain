"""Build the paraSustain sustainer schematic (fully wired, no labels).

Run with KiCad's python:  "C:\\Program Files\\KiCad\\10.0\\bin\\python.exe" tools/build_schematic.py
Writes hardware/paraSustain.kicad_sch (+ .expected.json with the intended netlist).

Layout idea: the RP2040 (U6) is mirrored so its GPIOs face left. Each block left of it sits so that
its signal pins are on the same rows as the GPIOs they use, which turns most connections into
straight horizontal wires: ADC bus on GPIO2-4, amp DIN/SD on GPIO12/16, controls on GPIO22-28,
battery sense on GPIO29. Flash, USB, crystal and SWD sit on the right, on the rows of their pins.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from schgen import Schematic  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "hardware", "paraSustain.kicad_sch")

R0402 = "Resistor_SMD:R_0402_1005Metric"
C0402 = "Capacitor_SMD:C_0402_1005Metric"
C0603 = "Capacitor_SMD:C_0603_1608Metric"
C0805 = "Capacitor_SMD:C_0805_2012Metric"
L0603 = "Inductor_SMD:L_0603_1608Metric"

# value -> (MPN) for generic passives (UNI-ROYAL 1% 0402 resistors, Samsung MLCCs)
RMPN = {"27": "0402WGF270JTCE", "33": "0402WGF330JTCE", "1k": "0402WGF1001TCE", "4.99k": "0402WGF4991TCE",
        "5.1k": "0402WGF5101TCE", "10k": "0402WGF1002TCE", "33k": "0402WGF3302TCE", "100k": "0402WGF1003TCE",
        "470k": "0402WGF4703TCE", "2.2M": "0402WGF2204TCE"}
CMPN = {("100nF", C0402): "CL05B104KO5NNNC", ("100nF", C0603): "CC0603KRX7R9BB104",
        ("1uF", C0402): "CL05A105KA5NQNC", ("10uF", C0805): "CL21A106KAYNNNE",
        ("22uF", C0805): "CL21A226MAQNNNE", ("15pF", C0402): "CL05C150JB5NNNC",
        ("180pF C0G", C0402): "CL05C181JB5NNNC", ("1nF", C0402): "CL05B102KB5NNNC",
        ("10uF 25V", C0805): "CL21A106KAYNNNE"}

s = Schematic(paper="A2", title="paraSustain - DIY guitar sustainer", rev="1.1", company="paraSustain",
              comments=["RP2040 + PCM1808 ADC + MAX98357A class-D driver amp",
                        "Every connection is a drawn wire: no net labels, no power ports",
                        "PWR_FLAG markers only tell ERC that a net is powered"])


def R(ref, val, x, y, rot=0, dnp=False, **kw):
    return s.part(ref, "Device:R", val, (x, y), rot=rot, footprint=R0402, dnp=dnp,
                  fields={"MPN": RMPN[val.split()[0]]}, **kw)


def C(ref, val, x, y, rot=0, fp=C0402, **kw):
    return s.part(ref, "Device:C", val, (x, y), rot=rot, footprint=fp, fields={"MPN": CMPN[(val, fp)]}, **kw)


def FB(ref, x, y, rot=0, **kw):
    return s.part(ref, "Device:FerriteBead", "600R@100MHz", (x, y), rot=rot, footprint=L0603,
                  fields={"MPN": "BLM18KG601SN1D"}, **kw)


# =====================================================================================
# POWER: 9 V battery -> Schottky -> AP63205 buck (5 V) -> BAT54C OR with USB -> AP2112 3.3 V
# =====================================================================================
s.note("POWER  (9 V battery -> 5 V buck -> 3.3 V LDO)", (20.32, 22.86), 2.54, bold=True)
J1 = s.part("J1", "Connector:Conn_01x02_Pin", "BATTERY 9V", (22.86, 45.72), ref_at=(22.86, 40.64),
            val_at=(22.86, 53.34), footprint="Connector_JST:JST_PH_B2B-PH-K_1x02_P2.00mm_Vertical",
            fields={"MPN": "B2B-PH-K-S"})
D1 = s.part("D1", "Diode:1N5819WS", "1N5819WS", (38.1, 45.72), rot=180, fields={"MPN": "1N5819WS"})
C1 = C("C1", "10uF 25V", 50.8, 53.34, fp=C0805)
C2 = C("C2", "100nF", 66.04, 53.34, fp=C0603)
R1 = R("R1", "100k", 78.74, 53.34)
R2 = R("R2", "33k", 78.74, 66.04)
C8 = C("C8", "100nF", 99.06, 66.04)
U1 = s.part("U1", "Regulator_Switching:AP63205WU", "AP63205WU", (124.46, 48.26), fields={"MPN": "AP63205WU-7"})
C3 = C("C3", "100nF", 142.24, 48.26, rot=90, ref_at=(142.24, 52.07), val_at=(142.24, 54.61))
L1 = s.part("L1", "Device:L", "4.7uH", (158.75, 38.1), rot=90, footprint="Inductor_SMD:L_Changjiang_FNR4030S",
            fields={"MPN": "FNR4030S4R7MT"})
C4 = C("C4", "22uF", 172.72, 45.72, fp=C0805)
C5 = C("C5", "22uF", 185.42, 45.72, fp=C0805)
D2 = s.part("D2", "Diode:BAT54C", "BAT54C", (198.12, 38.1), ref_at=(198.12, 30.48), val_at=(198.12, 33.02),
            fields={"MPN": "BAT54C,215"})
C6 = C("C6", "1uF", 205.74, 58.42)
U2 = s.part("U2", "Regulator_Linear:AP2112K-3.3", "AP2112K-3.3", (220.98, 53.34), fields={"MPN": "AP2112K-3.3TRG1"})
C7 = C("C7", "10uF", 238.76, 58.42, fp=C0805)

# =====================================================================================
# INPUT BUFFERS: pickup -> 100 nF -> 470k -> TLV9062 follower (2.2M bias to VREF=2.5 V) -> 4.99k/33k -> 1uF -> ADC
# (x0.81 into the PCM1808's 60k input: its 3 Vpp full scale is +-1.85 V at the op-amp, as with the old ADC)
# =====================================================================================
s.note("PICKUP INPUT BUFFERS  (2.2 Mohm load, unity gain, x0.81 into ADC)", (20.32, 106.68), 2.54, bold=True)
J2 = s.part("J2", "Connector:Conn_01x04_Pin", "PICKUPS", (25.4, 167.64),
            footprint="Connector_JST:JST_PH_B4B-PH-K_1x04_P2.00mm_Vertical", fields={"MPN": "B4B-PH-K-S"})
OPA = "Amplifier_Operational:TLV9062xD"
OPA_FP = "Package_SO:VSSOP-8_3x3mm_P0.65mm"
chains = {}
for tag, y, unit, refs in (("BR", 149.86, 1, (10, 11, 12, 13, 11, 12)), ("AUX", 190.5, 2, (14, 15, 16, 17, 14, 15))):
    rin, rb, rs, rg, cc, cf = refs
    cin = C("C%d" % (10 if tag == "BR" else 13), "100nF", 48.26, y, rot=90)
    r_in = R("R%d" % rin, "470k", 63.5, y, rot=90)
    r_b = R("R%d" % rb, "2.2M", 71.12, y - 7.62)
    u = s.part("U3", OPA, "TLV9062", (83.82, y + 2.54), unit=unit, footprint=OPA_FP,
               fields={"MPN": "TLV9062IDGKR"})
    r_s = R("R%d" % rs, "4.99k", 101.6, y + 2.54, rot=90)
    r_g = R("R%d" % rg, "33k", 110.49, y + 10.16)
    c_c = C("C%d" % cc, "1uF", 119.38, y + 2.54, rot=90)
    c_f = C("C%d" % cf, "180pF C0G", 130.81, y + 10.16)
    chains[tag] = dict(cin=cin, rin=r_in, rb=r_b, u=u, rs=r_s, rg=r_g, cc=c_c, cf=c_f)
U3C = s.part("U3", OPA, "TLV9062", (127.0, 120.65), unit=3, footprint=OPA_FP, fields={"MPN": "TLV9062IDGKR"})
C17 = C("C17", "100nF", 139.7, 120.65)
R18 = R("R18", "100k", 40.64, 120.65)
R19 = R("R19", "100k", 40.64, 133.35)
C16 = C("C16", "10uF", 30.48, 133.35, fp=C0805)

# =====================================================================================
# ADC: PCM1808 I2S master at 256 fs (MD0 = MD1 = 3V3; FMT = GND -> I2S), 12.288 MHz oscillator (always on)
# -> fs = 48 kHz. VCC (analog, 4.5-5.5 V) from the 5 V buck through FB1; VDD (digital) from 3.3 V.
# =====================================================================================
s.note("ADC  PCM1808, 48 kHz", (220.98, 129.54), 2.54, bold=True)
U4 = s.part("U4", "paraSustain:PCM1808", "PCM1808", (195.58, 175.26), mirror=True, fields={"MPN": "PCM1808PWR"},
            footprint="Package_SO:TSSOP-14_4.4x5mm_P0.65mm", ref_at=(195.58, 180.34), val_at=(195.58, 182.88))
FB1 = FB("FB1", 195.58, 143.51)
C24 = C("C24", "10uF", 185.42, 156.21, fp=C0805)
C25 = C("C25", "100nF", 172.72, 156.21)
C20 = C("C20", "10uF", 175.26, 191.77, fp=C0805)
C21 = C("C21", "100nF", 162.56, 191.77)
C22 = C("C22", "1uF", 228.6, 196.85)
C23 = C("C23", "100nF", 215.9, 196.85)
R22 = R("R22", "33", 233.68, 177.8, rot=90)
Y2 = s.part("Y2", "Oscillator:ASE-xxxMHz", "12.288MHz", (251.46, 185.42), mirror=True,
            fields={"MPN": "SX3M12.288B10F20TNN"}, ref_at=(262.89, 190.5), val_at=(262.89, 193.04))
C26 = C("C26", "100nF", 269.24, 181.61)

# =====================================================================================
# AMPLIFIER: MAX98357A I2S class-D (GAIN_SLOT open = 9 dB) -> ferrite + 1 nF filter -> driver coil
# =====================================================================================
s.note("DRIVER AMP  MAX98357A  (9 dB)", (220.98, 231.14), 2.54, bold=True)
U5 = s.part("U5", "Audio:MAX98357A", "MAX98357A", (304.8, 200.66), mirror=True, fields={"MPN": "MAX98357AETE+T"},
            ref_at=(297.18, 186.69), val_at=(297.18, 184.15))
C30 = C("C30", "10uF", 292.1, 128.27, fp=C0805)
C31 = C("C31", "100nF", 317.5, 128.27)
FB2 = FB("FB2", 276.86, 208.28, rot=90, ref_at=(276.86, 201.93), val_at=(276.86, 204.47))
FB3 = FB("FB3", 264.16, 213.36, rot=90, ref_at=(264.16, 217.17), val_at=(264.16, 219.71))
C32 = C("C32", "1nF", 241.3, 204.47, rot=180)
C33 = C("C33", "1nF", 246.38, 217.17)
J3 = s.part("J3", "Connector:Conn_01x02_Pin", "DRIVER COIL", (228.6, 208.28), ref_at=(228.6, 205.74),
            val_at=(228.6, 214.63), footprint="Connector_JST:JST_PH_B2B-PH-K_1x02_P2.00mm_Vertical",
            fields={"MPN": "B2B-PH-K-S"})

# =====================================================================================
# MCU: RP2040 + flash + crystal + buttons
# =====================================================================================
s.note("MCU  RP2040", (342.9, 104.14), 2.54, bold=True)
U6 = s.part("U6", "MCU_RaspberryPi:RP2040", "RP2040", (396.24, 200.66), mirror=True, fields={"MPN": "RP2040"},
            ref_at=(383.54, 250.19), val_at=(383.54, 252.73))
C47 = C("C47", "1uF", 342.9, 128.27)
C48 = C("C48", "100nF", 355.6, 128.27)
C49 = C("C49", "100nF", 368.3, 128.27)
c33 = [C("C%d" % (40 + i), "100nF", 419.1 + 10.16 * i, 128.27) for i in range(6)]
C50 = C("C50", "1uF", 480.06, 128.27)
C51 = C("C51", "100nF", 490.22, 128.27)
C52 = C("C52", "100nF", 500.38, 128.27)
R41 = R("R41", "10k", 431.8, 156.21)
SW1 = s.part("SW1", "Switch:SW_Push", "RESET", (444.5, 162.56),
             footprint="Button_Switch_SMD:SW_Push_1P1T_XKB_TS-1187A", fields={"MPN": "TS-1187A-B-A-B"})
R42 = R("R42", "10k", 429.26, 173.99)
R43 = R("R43", "1k", 436.88, 180.34, rot=90)
SW2 = s.part("SW2", "Switch:SW_Push", "BOOTSEL", (449.58, 180.34),
             footprint="Button_Switch_SMD:SW_Push_1P1T_XKB_TS-1187A", fields={"MPN": "TS-1187A-B-A-B"})
U7 = s.part("U7", "Memory_Flash:W25Q16JVSS", "W25Q16JV", (467.36, 203.2),
            footprint="Package_SO:SOIC-8_3.9x4.9mm_P1.27mm", fields={"MPN": "W25Q16JVSNIQ"})
C55 = C("C55", "100nF", 480.06, 210.82)
Y1 = s.part("Y1", "Device:Crystal_GND24", "12MHz", (441.96, 220.98), rot=90,
            footprint="Crystal:Crystal_SMD_3225-4Pin_3.2x2.5mm", fields={"MPN": "X322512MSB4SI"},
            ref_at=(434.34, 219.71), val_at=(434.34, 222.25))
R40 = R("R40", "1k", 429.26, 226.06, rot=90)
C53 = C("C53", "15pF", 454.66, 215.9, rot=90)
C54 = C("C54", "15pF", 454.66, 226.06, rot=90)
J5 = s.part("J5", "Connector_Generic:Conn_01x03", "SWD", (436.88, 236.22), dnp=True,
            footprint="Connector_PinHeader_1.27mm:PinHeader_1x03_P1.27mm_Vertical", fields={"MPN": "DNP"})

# =====================================================================================
# USB-C (UF2 flashing + tuning console)
# =====================================================================================
s.note("USB-C  (UF2 flashing + tuning console)", (485.14, 228.6), 2.54, bold=True)
R47 = R("R47", "27", 480.06, 185.42, rot=90, ref_at=(477.52, 182.88), val_at=(482.6, 182.88))
R46 = R("R46", "27", 492.76, 187.96, rot=90, ref_at=(490.22, 191.77), val_at=(495.3, 191.77))
U8 = s.part("U8", "Power_Protection:USBLC6-2SC6", "USBLC6-2SC6", (515.62, 185.42), fields={"MPN": "USBLC6-2SC6"},
            ref_at=(523.24, 201.93), val_at=(523.24, 204.47))
R44 = R("R44", "5.1k", 533.4, 175.26, rot=270, ref_at=(530.86, 172.72), val_at=(535.94, 172.72))
R45 = R("R45", "5.1k", 533.4, 180.34, rot=270, ref_at=(530.86, 182.88), val_at=(535.3, 182.88))
J6 = s.part("J6", "Connector:USB_C_Receptacle_USB2.0_16P", "USB-C", (556.26, 185.42), mirror=True,
            footprint="Connector_USB:USB_C_Receptacle_HRO_TYPE-C-31-M-12", fields={"MPN": "TYPE-C-31-M-12"},
            ref_at=(556.26, 157.48), val_at=(556.26, 160.02))

# =====================================================================================
# CONTROLS connector: rows line up with GPIO22..28; 330 ohm series resistor arrays in between
# =====================================================================================
s.note("GUITAR CONTROLS  (J4)", (304.8, 246.38), 2.54, bold=True)
J4 = s.part("J4", "Connector:Conn_01x09_Pin", "CONTROLS", (325.12, 226.06), ref_at=(316.23, 223.52),
            val_at=(316.23, 226.06), footprint="Connector_JST:JST_PH_B9B-PH-K_1x09_P2.00mm_Vertical",
            fields={"MPN": "B9B-PH-K-S"})
RN1 = s.part("RN1", "Device:R_Pack04", "4x330", (350.52, 220.98), rot=90, ref_at=(347.98, 215.9),
             val_at=(354.33, 215.9), footprint="Resistor_SMD:R_Array_Convex_4x0603",
             fields={"MPN": "4D03WGJ0331T5E"})
RN2 = s.part("RN2", "Device:R_Pack02", "2x330", (350.52, 231.14), rot=90, ref_at=(346.71, 240.03),
             val_at=(353.06, 240.03), footprint="Resistor_SMD:R_Array_Convex_2x0402",
             fields={"MPN": "2D02WGJ0331TCE"})

# =====================================================================================
# LEGEND: connector pinouts and the RP2040 pin map, for whoever wires the guitar
# =====================================================================================
s.note("CONNECTORS", (20.32, 287.02), 2.54, bold=True)
s.note("J1 battery:      1 +9 V   2 GND\n"
       "J2 pickups:      1 GND   2 bridge pickup hot   3 aux input hot (optional)   4 GND\n"
       "J3 driver coil:  1 coil +   2 coil -\n"
       "J4 controls:     1 GND   2 on/off switch   3 mode switch A   4 mode switch B   5 LED green\n"
       "                 6 key (no wire)   7 pot wiper   8 LED red   9 pot high end (pot low end to GND)\n"
       "J5 SWD (not fitted):  1 SWCLK   2 SWDIO   3 GND        J6 USB-C: firmware (UF2) + tuning console",
       (20.32, 305.44), 1.778)
s.note("RP2040 PIN MAP", (304.8, 287.02), 2.54, bold=True)
s.note("GPIO2 ADC DOUT   GPIO3 I2S BCK   GPIO4 I2S LRCK   (PCM1808 is the I2S clock master)\n"
       "GPIO12 amp DIN   GPIO16 amp SD (low = amp off)\n"
       "GPIO22 on/off   GPIO23 mode A   GPIO24 mode B   GPIO25 LED green (PWM)   GPIO27 LED red (PWM)\n"
       "GPIO26/ADC0 pot wiper   GPIO28 pot high end (driven high)   GPIO29/ADC3 battery sense (x 33k/133k)",
       (304.8, 299.72), 1.778)

# =====================================================================================
# NETS
# =====================================================================================
br, ax = chains["BR"], chains["AUX"]
GND_TRUNK = [
    [(17.78, 76.2), (241.3, 76.2)],                        # power block ground
    [(17.78, 76.2), (17.78, 271.78), (571.5, 271.78)],     # left spine + bottom rail
    [(571.5, 271.78), (571.5, 137.16), (287.02, 137.16)],  # right spine + decoupling row
    [(17.78, 140.97), (40.64, 140.97)],                    # VREF divider
    [(30.48, 165.1), (31.75, 165.1), (31.75, 140.97)],     # J2 pin 1
    [(30.48, 172.72), (31.75, 172.72), (31.75, 215.9)],    # J2 pin 4
    [(17.78, 215.9), (147.32, 215.9), (147.32, 128.27)],   # input block row + its spine
    [(147.32, 162.56), (185.42, 162.56)],                  # ADC supply caps
    [(147.32, 200.66), (271.78, 200.66)],                  # ADC / oscillator / coil filter row
    # driver amp: coil filter cap, amp ground pins, controls connector pin 1
    [(218.44, 200.66), (218.44, 223.52), (302.26, 223.52), (302.26, 213.36), (332.74, 213.36),
     (332.74, 215.9), (330.2, 215.9)],
    [(421.64, 170.18), (422.91, 170.18), (422.91, 137.16)],  # RP2040 TESTEN tied low
    [(396.24, 246.38), (396.24, 248.92), (571.5, 248.92)],   # RP2040 ground pad row
    [(447.04, 220.98), (459.74, 220.98)],                     # crystal case
    [(458.47, 215.9), (459.74, 215.9), (459.74, 248.92)],    # crystal load caps
    [(515.62, 193.04), (515.62, 213.36), (571.5, 213.36)],   # USB ESD + connector
    [(529.59, 175.26), (527.05, 175.26), (527.05, 180.34), (529.59, 180.34)],  # CC resistors
    [(527.05, 175.26), (527.05, 137.16)],
]
s.net("GND", [
    (J1, "2"), (C1, "2"), (C2, "2"), (R2, "2"), (C8, "2"), (U1, "4"), (C4, "2"), (C5, "2"), (C6, "2"), (U2, "2"),
    (C7, "2"), (J2, "1"), (J2, "4"), (br["rg"], "2"), (br["cf"], "2"), (ax["rg"], "2"), (ax["cf"], "2"),
    (R19, "2"), (C16, "2"), (U3C, "4"), (C17, "2"), (U4, "2"), (U4, "5"), (U4, "12"), (C20, "2"), (C21, "2"), (C22, "2"), (C23, "2"),
    (C24, "2"), (C25, "2"), (Y2, "2"), (C26, "2"), (U5, "3"), (U5, "17"), (C30, "2"), (C31, "2"),
    (C32, "2"), (C33, "2"), (U6, "57"), (U6, "19"), (C47, "2"), (C48, "2"), (C49, "2"),
    *[(c, "2") for c in c33], (C50, "2"), (C51, "2"), (C52, "2"), (Y1, "2"), (C53, "2"), (C54, "2"),
    (SW1, "2"), (SW2, "2"), (U7, "4"), (C55, "2"), (J6, "A1"), (J6, "SH"), (R44, "2"), (R45, "2"), (U8, "2"),
    (J5, "3"), (J4, "1"),
], trunk=GND_TRUNK, flag=(22.86, 71.12))

# power
s.net("VBAT_IN", [(J1, "1"), (D1, "2")])
s.net("VIN", [(D1, "1"), (C1, "1"), (C2, "1"), (R1, "1"), (U1, "3"), (U1, "2")], flag=(104.14, 40.64),
      trunk=[(41.91, 45.72), (114.3, 45.72)])
s.net("VBAT_SENSE", [(R1, "2"), (R2, "1"), (C8, "1"), (U6, "41")],
      trunk=[(370.84, 238.76), (365.76, 238.76), (365.76, 256.54), (152.4, 256.54), (152.4, 83.82),
             (91.44, 83.82), (91.44, 59.69)])
s.net("BST", [(U1, "6"), (C3, "1")])
s.net("SW", [(U1, "5"), (L1, "1"), (C3, "2")],
      trunk=[(134.62, 45.72), (135.89, 45.72), (135.89, 38.1), (154.94, 38.1)])
s.net("V5", [(L1, "2"), (C4, "1"), (C5, "1"), (U1, "1"), (D2, "1"), (U3C, "8"), (C17, "1"), (R18, "1"),
             (U5, "7"), (C30, "1"), (C31, "1"), (FB1, "1")], flag=(177.8, 33.02),
      trunk=[[(162.56, 38.1), (190.5, 38.1)],
             [(134.62, 50.8), (135.89, 50.8), (135.89, 58.42), (166.37, 58.42), (166.37, 38.1)],
             [(166.37, 58.42), (166.37, 91.44)],
             [(25.4, 91.44), (304.8, 91.44), (304.8, 187.96)],
             [(195.58, 91.44), (195.58, 139.7)]])                  # down to the ADC's analog supply filter
s.net("VLDO", [(D2, "3"), (C6, "1"), (U2, "1"), (U2, "3")], flag=(205.74, 45.72))
s.net("VBUS", [(J6, "A4"), (U8, "5"), (D2, "2")],
      trunk=[[(205.74, 38.1), (530.86, 38.1), (530.86, 170.18), (541.02, 170.18)],
             [(530.86, 170.18), (515.62, 170.18), (515.62, 180.34)]])
s.net("3V3", [(U2, "5"), (C7, "1"), (U4, "4"), (U4, "10"), (U4, "11"), (C22, "1"), (C23, "1"), (U6, "1"), (U6, "44"), (U6, "43"), (U6, "48"),
              *[(c, "1") for c in c33], (C50, "1"), (C51, "1"), (C52, "1"), (U7, "8"), (C55, "1"),
              (R41, "1"), (R42, "1"), (Y2, "4"), (Y2, "1"), (C26, "1")],
      trunk=[[(228.6, 50.8), (248.92, 50.8), (248.92, 115.57), (500.38, 115.57)],
             [(248.92, 115.57), (215.9, 115.57), (215.9, 193.04)],   # ADC VDD and its MD0/MD1 straps
             [(266.7, 115.57), (266.7, 175.26), (251.46, 175.26)],
             [(393.7, 142.24), (467.36, 142.24), (467.36, 190.5)], [(411.48, 142.24), (411.48, 115.57)]])
s.net("5VA", [(FB1, "2"), (U4, "3"), (C24, "1"), (C25, "1")], flag=(180.34, 147.32))
s.net("1V1", [(U6, "45"), (U6, "23"), (C47, "1"), (C48, "1"), (C49, "1")],
      trunk=[(342.9, 120.65), (388.62, 120.65)])

# input chains
for tag, ch, ain, y in (("BR", br, "14", 149.86), ("AUX", ax, "13", 190.5)):
    u = ch["u"]
    plus, minus, out = ("3", "2", "1") if tag == "BR" else ("5", "6", "7")
    s.net(tag + "_IN", [(J2, "2" if tag == "BR" else "3"), (ch["cin"], "1")],
          trunk=[(30.48, y + 17.78 if tag == "BR" else y - 20.32), (34.29, y + 17.78 if tag == "BR" else y - 20.32),
                 (34.29, y), (44.45, y)])
    s.net(tag + "_AC", [(ch["cin"], "2"), (ch["rin"], "1")])
    s.net(tag + "_INP", [(ch["rin"], "2"), (u, plus), (ch["rb"], "2")])
    s.net(tag + "_BUF", [(u, out), (u, minus), (ch["rs"], "1")])
    s.net(tag + "_DIV", [(ch["rs"], "2"), (ch["rg"], "1"), (ch["cc"], "1")])
    xv, yr = (140.97, 170.18) if tag == "BR" else (138.43, 175.26)   # AINL turns left of AINR: no crossing
    s.net("AINR" if tag == "BR" else "AINL", [(ch["cc"], "2"), (ch["cf"], "1"), (U4, ain)],
          trunk=[(123.19, y + 2.54), (xv, y + 2.54), (xv, yr), (182.88, yr)])
s.net("VREF", [(R18, "2"), (R19, "1"), (C16, "1"), (br["rb"], "1"), (ax["rb"], "1")],
      trunk=[[(30.48, 127.0), (71.12, 127.0), (71.12, 138.43)],
             [(55.88, 127.0), (55.88, 175.26), (71.12, 175.26), (71.12, 179.07)]])

# ADC + clock (oscillator enable tied to 3V3: always running)
s.net("ADC_VREF", [(U4, "1"), (C20, "1"), (C21, "1")])
s.net("ADC_DOUT", [(U4, "9"), (U6, "4")])
s.net("I2S_SCLK", [(U4, "8"), (U6, "5"), (U5, "16")],
      trunk=[(317.5, 195.58), (322.58, 195.58), (322.58, 170.18)])
s.net("I2S_LRCK", [(U4, "7"), (U6, "6"), (U5, "14")],
      trunk=[(317.5, 198.12), (327.66, 198.12), (327.66, 172.72)])
s.net("MCLK", [(U4, "6"), (R22, "1")])
s.net("OSC_OUT", [(Y2, "3"), (R22, "2")])

# amp
s.net("AMP_DIN", [(U5, "1"), (U6, "15")])
s.net("AMP_SD", [(U5, "4"), (U6, "27")])
s.net("AMP_OUTP", [(U5, "9"), (FB2, "2")],
      trunk=[(292.1, 193.04), (287.02, 193.04), (287.02, 208.28), (280.67, 208.28)])
s.net("AMP_OUTN", [(U5, "10"), (FB3, "2")],
      trunk=[(292.1, 195.58), (289.56, 195.58), (289.56, 213.36), (267.97, 213.36)])
s.net("DRV_P", [(FB2, "1"), (C32, "1"), (J3, "1")], trunk=[(233.68, 208.28), (273.05, 208.28)])
s.net("DRV_N", [(FB3, "1"), (C33, "1"), (J3, "2")],
      trunk=[(233.68, 210.82), (236.22, 210.82), (236.22, 213.36), (260.35, 213.36)])
s.nc(U5, "2")

# MCU support
s.net("XIN", [(U6, "20"), (Y1, "3"), (C53, "1")])          # crystal is symmetric: pad 3 on XIN
s.net("XOUT", [(U6, "21"), (R40, "1")])
s.net("XOUT_X", [(R40, "2"), (Y1, "1"), (C54, "1")])
s.net("RUN", [(U6, "26"), (R41, "2"), (SW1, "1")],
      trunk=[(421.64, 177.8), (425.45, 177.8), (425.45, 162.56), (439.42, 162.56)])
s.net("QSPI_SS", [(U6, "56"), (U7, "1"), (R42, "2"), (R43, "1")])
s.net("BOOTSEL", [(R43, "2"), (SW2, "1")])
for pin_u6, pin_u7, nm in (("52", "6", "QSPI_SCLK"), ("53", "5", "QSPI_SD0"), ("55", "2", "QSPI_SD1"),
                           ("54", "3", "QSPI_SD2"), ("51", "7", "QSPI_SD3")):
    s.net(nm, [(U6, pin_u6), (U7, pin_u7)])
s.net("USB_DM", [(U6, "46"), (R47, "1")], trunk=[(421.64, 185.42), (476.25, 185.42)])
s.net("USB_DP", [(U6, "47"), (R46, "1")], trunk=[(421.64, 187.96), (488.95, 187.96)])
s.net("USB_DM_C", [(R47, "2"), (U8, "1"), (U8, "6"), (J6, "A7"), (J6, "B7")],
      trunk=[[(483.87, 185.42), (510.54, 185.42)], [(520.7, 185.42), (541.02, 185.42)],
             [(508.0, 185.42), (508.0, 172.72), (523.24, 172.72), (523.24, 185.42)],
             [(539.75, 185.42), (539.75, 182.88), (541.02, 182.88)]])
s.net("USB_DP_C", [(R46, "2"), (U8, "3"), (U8, "4"), (J6, "A6"), (J6, "B6")],
      trunk=[[(496.57, 187.96), (510.54, 187.96)], [(520.7, 187.96), (541.02, 187.96)],
             [(509.27, 187.96), (509.27, 198.12), (521.97, 198.12), (521.97, 187.96)],
             [(538.48, 187.96), (538.48, 190.5), (541.02, 190.5)]])
s.net("CC1", [(J6, "A5"), (R44, "1")])
s.net("CC2", [(J6, "B5"), (R45, "1")],
      trunk=[(541.02, 177.8), (538.48, 177.8), (538.48, 180.34), (537.21, 180.34)])
s.net("SWCLK", [(U6, "24"), (J5, "1")])
s.net("SWDIO", [(U6, "25"), (J5, "2")])

# controls  (J4: 1 GND, 2 SW_ON, 3 MODE_A, 4 MODE_B, 5 LED_G, 6 key/NC, 7 POT, 8 LED_R, 9 POT_HI)
s.net("POT_HI", [(J4, "9"), (U6, "40")])                   # GPIO28 driven high powers the pot
for jp, rj, rg, gp, nm in (("2", "5", "4", "34", "SW_ON"), ("3", "6", "3", "35", "MODE_A"),
                           ("4", "7", "2", "36", "MODE_B"), ("5", "8", "1", "37", "LED_G")):
    s.net(nm + "_J", [(J4, jp), (RN1, rj)])
    s.net(nm, [(RN1, rg), (U6, gp)])
for jp, rj, rg, gp, nm in (("7", "3", "2", "38", "POT"), ("8", "4", "1", "39", "LED_R")):
    s.net(nm + "_J", [(J4, jp), (RN2, rj)])
    s.net(nm, [(RN2, rg), (U6, gp)])
s.nc(J4, "6")

# unused pins: GPIO0,1,5-11,13-15,17-21
s.nc(U6, "2", "3", "7", "8", "9", "11", "12", "13", "14", "16", "17", "18", "28", "29", "30", "31", "32")
s.nc(J6, "A8", "B8")

if __name__ == "__main__":
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    s.write(OUT)
    print("wrote", OUT)
