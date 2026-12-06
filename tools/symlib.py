"""Load KiCad stock library symbols, flatten derived symbols, expose pins and body geometry."""
import copy
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sexp import parse, find, find1, Sym  # noqa: E402

KICAD = r"C:\Program Files\KiCad\10.0"
SYMDIR = os.path.join(KICAD, "share", "kicad", "symbols")
# the project's own library (parts the stock libraries lack); hardware/sym-lib-table points KiCad at it too
PROJECT_SYMDIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hardware")

_libs = {}
_cache = {}


class Pin:
    def __init__(self, unit, number, name, etype, x, y, angle, length, hidden):
        self.unit = unit
        self.number = number
        self.name = name
        self.etype = etype
        self.x = x
        self.y = y
        self.angle = angle      # direction from connection point toward the body (lib coords, Y up)
        self.length = length
        self.hidden = hidden

    def __repr__(self):
        return "Pin(%s %s u%d @%.2f,%.2f a%d)" % (self.number, self.name, self.unit, self.x, self.y, self.angle)


class Symbol:
    def __init__(self, lib_id, sexp):
        self.lib_id = lib_id
        self.sexp = sexp
        self.pins = []
        self.unit_bbox = {}     # unit -> (xmin, ymin, xmax, ymax) lib coords, unit 0 = common
        self.props = {p[1]: p for p in find(sexp, "property")}
        self.is_power = find1(sexp, "power") is not None
        self._scan()

    def prop(self, name, default=""):
        p = self.props.get(name)
        return p[2] if p else default

    @property
    def units(self):
        us = sorted({p.unit for p in self.pins if p.unit > 0})
        return us or [1]

    def unit_pins(self, unit):
        return [p for p in self.pins if p.unit in (0, unit)]

    def bbox(self, unit):
        boxes = [self.unit_bbox[u] for u in (0, unit) if u in self.unit_bbox]
        if not boxes:
            return None
        return (min(b[0] for b in boxes), min(b[1] for b in boxes),
                max(b[2] for b in boxes), max(b[3] for b in boxes))

    def _scan(self):
        for sub in find(self.sexp, "symbol"):
            parts = str(sub[1]).rsplit("_", 2)
            unit = int(parts[-2])
            pts = []
            for item in sub[2:]:
                if not isinstance(item, list) or not item:
                    continue
                k = item[0]
                if k == "rectangle":
                    s, e = find1(item, "start"), find1(item, "end")
                    pts += [(float(s[1]), float(s[2])), (float(e[1]), float(e[2]))]
                elif k in ("polyline", "bezier"):
                    for xy in find(find1(item, "pts"), "xy"):
                        pts.append((float(xy[1]), float(xy[2])))
                elif k == "circle":
                    c, r = find1(item, "center"), float(find1(item, "radius")[1])
                    cx, cy = float(c[1]), float(c[2])
                    pts += [(cx - r, cy - r), (cx + r, cy + r)]
                elif k == "arc":
                    for key in ("start", "mid", "end"):
                        v = find1(item, key)
                        if v:
                            pts.append((float(v[1]), float(v[2])))
                elif k == "pin":
                    at = find1(item, "at")
                    ln = find1(item, "length")
                    hidden = any(x == "hide" for x in item) or any(
                        isinstance(x, list) and x[:2] == ["hide", "yes"] for x in item)
                    self.pins.append(Pin(unit, str(find1(item, "number")[1]), str(find1(item, "name")[1]),
                                         str(item[1]), float(at[1]), float(at[2]),
                                         int(round(float(at[3]))) if len(at) > 3 else 0,
                                         float(ln[1]) if ln else 0.0, hidden))
            if pts:
                xs = [p[0] for p in pts]
                ys = [p[1] for p in pts]
                bb = (min(xs), min(ys), max(xs), max(ys))
                old = self.unit_bbox.get(unit)
                if old:
                    bb = (min(bb[0], old[0]), min(bb[1], old[1]), max(bb[2], old[2]), max(bb[3], old[3]))
                self.unit_bbox[unit] = bb


def _lib(name):
    if name not in _libs:
        path = os.path.join(PROJECT_SYMDIR, name + ".kicad_sym")
        if not os.path.isfile(path):
            path = os.path.join(SYMDIR, name + ".kicad_sym")
        with open(path, encoding="utf-8") as f:
            root = parse(f.read())[0]
        _libs[name] = {s[1]: s for s in find(root, "symbol")}
    return _libs[name]


def _flatten(libname, name):
    syms = _lib(libname)
    if name not in syms:
        raise KeyError("%s:%s not found" % (libname, name))
    s = syms[name]
    ext = find1(s, "extends")
    if not ext:
        return copy.deepcopy(s)
    parent = _flatten(libname, str(ext[1]))
    out = [s[0], name]
    child_props = {p[1]: p for p in find(s, "property")}
    pname = str(parent[1])
    for item in parent[2:]:
        if isinstance(item, list) and item and item[0] == "property":
            continue
        if isinstance(item, list) and item and item[0] == "symbol":
            sub = copy.deepcopy(item)
            sub[1] = name + str(sub[1])[len(pname):]
            out.append(sub)
            continue
        out.append(copy.deepcopy(item))
    # KiCad's flatten starts from the parent and lets the child's fields override same-named ones;
    # parent-only properties (e.g. ki_locked) survive. Properties go before the sub-symbols.
    props = []
    for p in find(parent, "property"):
        props.append(copy.deepcopy(child_props.get(p[1], p)))
    parent_names = {p[1] for p in find(parent, "property")}
    props += [copy.deepcopy(p) for n, p in child_props.items() if n not in parent_names]
    first_sub = next(i for i, x in enumerate(out) if isinstance(x, list) and x and x[0] == "symbol")
    for p in reversed(props):
        out.insert(first_sub, p)
    return out


def load(lib_id):
    if lib_id not in _cache:
        libname, name = lib_id.split(":", 1)
        s = _flatten(libname, name)
        s[1] = lib_id
        _cache[lib_id] = Symbol(lib_id, s)
    return _cache[lib_id]


def rot_xy(x, y, rot):
    """Lib coords (Y up) rotated by rot degrees CCW, returned as schematic offset (Y down)."""
    a = math.radians(rot)
    c, s = round(math.cos(a)), round(math.sin(a))
    rx = x * c - y * s
    ry = x * s + y * c
    return rx, -ry


def dir_vec(angle_deg, rot):
    """Unit vector (schematic coords) for a lib-frame direction angle after symbol rotation."""
    a = math.radians(angle_deg + rot)
    return int(round(math.cos(a))), -int(round(math.sin(a)))
