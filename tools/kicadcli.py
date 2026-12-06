"""Thin wrappers around kicad-cli for netlist, ERC and DRC checks."""
import json
import os
import subprocess
import tempfile
import xml.etree.ElementTree as ET

CLI = r"C:\Program Files\KiCad\10.0\bin\kicad-cli.exe"


def _run(args):
    r = subprocess.run([CLI] + args, capture_output=True, text=True)
    if r.returncode not in (0, 5):     # 5 = violations found for erc/drc with --exit-code-violations
        raise RuntimeError("kicad-cli %s failed (%d):\n%s\n%s" % (" ".join(args), r.returncode, r.stdout, r.stderr))
    return r


def netlist(sch_path):
    """Return {net_name: set("REF.PIN")} from the schematic, skipping virtual (#) parts."""
    out = os.path.join(tempfile.mkdtemp(), "net.xml")
    _run(["sch", "export", "netlist", "--format", "kicadxml", "-o", out, sch_path])
    root = ET.parse(out).getroot()
    nets = {}
    for net in root.iter("net"):
        nodes = {"%s.%s" % (n.get("ref"), n.get("pin")) for n in net.iter("node") if not n.get("ref").startswith("#")}
        if nodes:
            nets[net.get("name")] = nodes
    return nets


def netlist_components(sch_path):
    out = os.path.join(tempfile.mkdtemp(), "net.xml")
    _run(["sch", "export", "netlist", "--format", "kicadxml", "-o", out, sch_path])
    root = ET.parse(out).getroot()
    comps = {}
    for c in root.iter("comp"):
        ref = c.get("ref")
        fields = {f.get("name"): (f.text or "") for f in c.iter("field")}
        props = {pr.get("name") for pr in c.iter("property")}
        comps[ref] = {"value": (c.findtext("value") or ""), "footprint": (c.findtext("footprint") or ""),
                      "fields": fields, "uuid": (c.findtext("tstamps") or "").strip(), "dnp": "dnp" in props}
    return comps


def compare_nets(expected, actual):
    """expected: {name: iterable("REF.PIN")}; actual: from netlist(). Returns list of error strings."""
    errs = []
    where = {}
    for name, nodes in actual.items():
        for n in nodes:
            where[n] = name
    claimed = {}
    for name, nodes in expected.items():
        nodes = set(nodes)
        hits = {where.get(n) for n in nodes}
        if None in hits:
            errs.append("net %s: pins missing from netlist: %s" % (name, sorted(n for n in nodes if n not in where)))
            hits.discard(None)
        if len(hits) > 1:
            errs.append("net %s is split across %s" % (name, sorted(hits)))
        for h in hits:
            extra = actual[h] - nodes
            if extra:
                errs.append("net %s has unexpected pins %s" % (name, sorted(extra)))
            if h in claimed and claimed[h] != name:
                errs.append("nets %s and %s are shorted (%s)" % (claimed[h], name, h))
            claimed[h] = name
    exp_nodes = set().union(*[set(v) for v in expected.values()]) if expected else set()
    for name, nodes in actual.items():
        if len(nodes) > 1 and not (nodes & exp_nodes):
            errs.append("unexpected connection %s: %s" % (name, sorted(nodes)))
    return errs


def erc(sch_path):
    out = os.path.join(tempfile.mkdtemp(), "erc.json")
    _run(["sch", "erc", "--format", "json", "--severity-all", "-o", out, sch_path])
    with open(out, encoding="utf-8") as f:
        rep = json.load(f)
    vs = []
    for sh in rep.get("sheets", []):
        vs += sh.get("violations", [])
    return vs


def drc(pcb_path, refill=True, parity=True):
    out = os.path.join(tempfile.mkdtemp(), "drc.json")
    args = ["pcb", "drc", "--format", "json", "--severity-all"] + (["--schematic-parity"] if parity else [])
    if refill:
        args.append("--refill-zones")
    _run(args + ["-o", out, pcb_path])
    with open(out, encoding="utf-8") as f:
        return json.load(f)
