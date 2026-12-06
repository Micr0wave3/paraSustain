import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sexp import parse, find, find1  # noqa: E402

LIB = r"C:\Program Files\KiCad\10.0\share\kicad\symbols"
_cache = {}


def load(lib):
    if lib not in _cache:
        with open(os.path.join(LIB, lib + ".kicad_sym"), encoding="utf-8") as f:
            _cache[lib] = parse(f.read())[0]
    return _cache[lib]


def get(lib, name):
    root = load(lib)
    for s in find(root, "symbol"):
        if s[1] == name:
            return s
    raise KeyError(name)


def props(s):
    return {p[1]: p[2] for p in find(s, "property")}


def pins(s, lib):
    ext = find1(s, "extends")
    out = []
    if ext:
        out += pins(get(lib, ext[1]), lib)
    for u in find(s, "symbol"):
        for p in find(u, "pin"):
            at = find1(p, "at")
            nm = find1(p, "name")
            nu = find1(p, "number")
            hidden = any(x == 'hide' for x in p) or any(isinstance(x, list) and x[:2] == ['hide', 'yes'] for x in p)
            out.append((u[1], nu[1], nm[1], str(p[1]), float(at[1]), float(at[2]),
                        float(at[3]) if len(at) > 3 else 0, 'H' if hidden else ''))
    return out


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        lib, name = arg.split(":")
        s = get(lib, name)
        pr = props(s)
        print("=====", arg, "| FP:", pr.get("Footprint"), "| DS:", pr.get("Datasheet"))
        print("  desc:", pr.get("Description"))
        ext = find1(s, "extends")
        if ext:
            print("  extends", ext[1])
        for p in pins(s, lib):
            print("  ", p)
