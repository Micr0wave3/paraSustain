"""JLCPCB fabrication and assembly outputs for paraSustain, written to hardware/fab/. Run with KiCad's python:
   "C:\\Program Files\\KiCad\\10.0\\bin\\python.exe" tools/export_fab.py

Gerbers and drill follow JLCPCB's KiCad guide (Protel extensions, no X2 attributes, soldermask subtracted from
silkscreen, Excellon in mm with decimal zeros, PTH and NPTH in separate files) and are zipped for upload.  The BOM
and CPL use JLCPCB's column names (the BOM carries each line's LCSC part number); the do-not-populate SWD header (J5)
is left out of both.
"""
import csv
import os
import re
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kicadcli  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HW = os.path.join(ROOT, "hardware")
SCH = os.path.join(HW, "paraSustain.kicad_sch")
PCB = os.path.join(HW, "paraSustain.kicad_pcb")
FAB = os.path.join(HW, "fab")

GERBER_ZIP = "paraSustain-gerbers.zip"
BOM = "paraSustain-bom.csv"
CPL = "paraSustain-cpl.csv"
PDF = "paraSustain-schematic.pdf"
RENDER_TOP = "paraSustain-3d-top.png"
RENDER_BOTTOM = "paraSustain-3d-bottom.png"
OUTPUTS = (GERBER_ZIP, BOM, CPL, PDF, RENDER_TOP, RENDER_BOTTOM)

LAYERS = "F.Cu,In1.Cu,In2.Cu,B.Cu,F.Paste,F.Silkscreen,B.Silkscreen,F.Mask,B.Mask,Edge.Cuts"

# LCSC (= JLCPCB parts library) number for each schematic MPN, looked up on lcsc.com in December 2026; every one
# was in stock then (the CS5343 ADC, C323607, was not and is replaced by the PCM1808).
# Stock changes: JLCPCB's BOM upload shows each line's current stock before you order.
LCSC = {
    # resistors (UNI-ROYAL 0402 1 %, arrays 5 %)
    "0402WGF1001TCE": "C11702", "0402WGF1002TCE": "C25744", "0402WGF1003TCE": "C25741",
    "0402WGF2204TCE": "C11490", "0402WGF270JTCE": "C25100", "0402WGF3302TCE": "C25779",
    "0402WGF330JTCE": "C25105", "0402WGF4703TCE": "C25790", "0402WGF4991TCE": "C25903",
    "0402WGF5101TCE": "C25905", "2D02WGJ0331TCE": "C425334", "4D03WGJ0331T5E": "C12018",
    # capacitors
    "CC0603KRX7R9BB104": "C14663", "CL05A105KA5NQNC": "C52923", "CL05B102KB5NNNC": "C14442",
    "CL05B104KO5NNNC": "C1525", "CL05C150JB5NNNC": "C86285", "CL05C181JB5NNNC": "C12209",
    "CL21A106KAYNNNE": "C15850", "CL21A226MAQNNNE": "C45783",
    # magnetics, diodes, crystal, oscillator
    "FNR4030S4R7MT": "C167874", "BLM18KG601SN1D": "C85833", "1N5819WS": "C191023", "BAT54C,215": "C37704",
    "X322512MSB4SI": "C9002", "SX3M12.288B10F20TNN": "C7431335",
    # ICs
    "AP63205WU-7": "C2071056", "AP2112K-3.3TRG1": "C51118", "TLV9062IDGKR": "C398356", "PCM1808PWR": "C55513",
    "MAX98357AETE+T": "C910544", "RP2040": "C2040", "W25Q16JVSNIQ": "C2456211", "USBLC6-2SC6": "C7519",
    # connectors, switch
    "B2B-PH-K-S": "C131337", "B4B-PH-K-S": "C131334", "B9B-PH-K-S": "C157968", "TYPE-C-31-M-12": "C165948",
    "TS-1187A-B-A-B": "C318884",
}


def natural(ref):
    m = re.match(r"([A-Za-z]+)(\d+)$", ref)
    return (m.group(1), int(m.group(2))) if m else (ref, 0)


def gerbers(out):
    tmp = tempfile.mkdtemp()
    kicadcli._run(["pcb", "export", "gerbers", "-o", tmp + os.sep, "-l", LAYERS, "--subtract-soldermask", "--no-x2",
                   "--no-netlist", "--check-zones", PCB])
    kicadcli._run(["pcb", "export", "drill", "-o", tmp + os.sep, "--format", "excellon", "--excellon-units", "mm",
                   "--excellon-zeros-format", "decimal", "--excellon-oval-format", "alternate",
                   "--excellon-separate-th", "--generate-map", "--map-format", "gerberx2", PCB])
    path = os.path.join(out, GERBER_ZIP)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(os.listdir(tmp)):
            z.write(os.path.join(tmp, name), name)
    return path


def bom(out):
    comps = kicadcli.netlist_components(SCH)
    groups = {}
    for ref, c in comps.items():
        if c.get("dnp"):
            continue
        key = (c["value"], c["footprint"].split(":", 1)[-1], c["fields"].get("MPN", ""))
        groups.setdefault(key, []).append(ref)
    path = os.path.join(out, BOM)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Comment", "Designator", "Footprint", "LCSC Part #", "MPN", "Quantity"])
        for (value, fp, mpn), refs in sorted(groups.items(), key=lambda kv: natural(min(kv[1], key=natural))):
            refs.sort(key=natural)
            w.writerow([value, ",".join(refs), fp, LCSC.get(mpn, ""), mpn, len(refs)])
    return path


def cpl(out):
    tmp = os.path.join(tempfile.mkdtemp(), "pos.csv")
    kicadcli._run(["pcb", "export", "pos", "-o", tmp, "--format", "csv", "--units", "mm", "--side", "front",
                   "--exclude-dnp", PCB])
    with open(tmp, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    path = os.path.join(out, CPL)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
        for r in sorted(rows, key=lambda r: natural(r["Ref"])):
            w.writerow([r["Ref"], "%.4f" % float(r["PosX"]), "%.4f" % float(r["PosY"]),
                        "Top" if r["Side"].lower() == "top" else "Bottom", "%g" % (float(r["Rot"]) % 360)])
    return path


def schematic_pdf(out):
    path = os.path.join(out, PDF)
    kicadcli._run(["sch", "export", "pdf", "-o", path, SCH])
    return path


def renders(out):
    paths = []
    for side, name in (("top", RENDER_TOP), ("bottom", RENDER_BOTTOM)):
        path = os.path.join(out, name)
        kicadcli._run(["pcb", "render", "-o", path, "--side", side, "--width", "1600", "--height", "1000",
                       "--quality", "high", "--background", "opaque", PCB])
        paths.append(path)
    return paths


def export(out=FAB):
    os.makedirs(out, exist_ok=True)
    return [gerbers(out), bom(out), cpl(out), schematic_pdf(out)] + renders(out)


if __name__ == "__main__":
    for p in export():
        print("%8d  %s" % (os.path.getsize(p), p))
