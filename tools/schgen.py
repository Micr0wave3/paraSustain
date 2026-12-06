"""Generate KiCad 10 schematics where every connection is a drawn wire (no labels, no power ports)."""
import datetime
import os
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sexp import dumps, Sym, find1  # noqa: E402
import symlib  # noqa: E402
from schroute import Grid, G, DIRS, OPP, RouteError, dir_index  # noqa: E402

PAPER = {"A4": (297, 210), "A3": (420, 297), "A2": (594, 420), "A1": (841, 594)}
CHAR_W = 1.05       # approx width of one 1.27 mm character in KiCad's stroke font
S = Sym


def _font(size=1.27):
    return [S("effects"), [S("font"), [S("size"), size, size]]]


class Part:
    def __init__(self, sch, ref, lib_id, value, at, rot, unit, fields, footprint, dnp, ref_at, val_at, hide_value,
                 mirror=False):
        self.sch = sch
        self.mirror = mirror
        if mirror and rot % 360 not in (0, 180):
            raise ValueError("mirror is only supported with rot 0/180")
        self.ref = ref
        self.lib_id = lib_id
        self.sym = symlib.load(lib_id)
        self.value = value
        self.at = at
        self.rot = rot % 360
        self.unit = unit
        self.fields = dict(fields or {})
        self.footprint = footprint if footprint is not None else self.sym.prop("Footprint")
        self.dnp = dnp
        self.ref_at = ref_at
        self.val_at = val_at
        self.hide_value = hide_value
        self.pins = {}
        for p in self.sym.unit_pins(unit):
            self.pins.setdefault(p.number, p)

    def _abs(self, x, y):
        dx, dy = symlib.rot_xy(x, y, self.rot)
        if self.mirror:
            dx = -dx
        return round(self.at[0] + dx, 4), round(self.at[1] + dy, 4)

    def pin(self, num):
        if num not in self.pins:
            raise KeyError("%s has no pin %s in unit %d" % (self.ref, num, self.unit))
        return self.pins[num]

    def p(self, num):
        pin = self.pin(num)
        return self._abs(pin.x, pin.y)

    def inward(self, num):
        vx, vy = symlib.dir_vec(self.pin(num).angle, self.rot)
        return dir_index((-vx if self.mirror else vx, vy))

    def outward(self, num):
        return OPP[self.inward(num)]

    def stacked(self, num):
        """All pin numbers of this unit sharing num's connection point."""
        x, y = self.p(num)
        return sorted({n for n in self.pins if self.p(n) == (x, y)})

    def body_rect(self):
        bb = self.sym.bbox(self.unit)
        if not bb:
            return None
        a = self._abs(bb[0], bb[1])
        b = self._abs(bb[2], bb[3])
        return min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])

    def field_layout(self):
        """Return [(name, text, (x, y), angle, justify, hidden)] for Reference and Value."""
        small = len(self.sym.pins) <= 3 and not self.sym.is_power
        angle = 90 if self.rot in (90, 270) else 0
        out = []
        ref_txt, val_txt = self.ref, self.value
        if self.ref_at or self.val_at or small:
            pts = [self.p(n) for n in self.pins]
            horizontal = (max(x for x, _ in pts) - min(x for x, _ in pts)) > (max(y for _, y in pts) - min(y for _, y in pts))
            if not horizontal:
                rect = self.body_rect() or (self.at[0] - 1, self.at[1] - 2, self.at[0] + 1, self.at[1] + 2)
                xr = rect[2] + 1.0
                rp = self.ref_at or (xr + 0.5 * CHAR_W * len(ref_txt), self.at[1] - 1.27)
                vp = self.val_at or (xr + 0.5 * CHAR_W * len(val_txt), self.at[1] + 1.27)
            else:   # pins left/right: reference above the body, value below it
                rect = self.body_rect() or (self.at[0] - 2, self.at[1] - 1, self.at[0] + 2, self.at[1] + 1)
                rp = self.ref_at or (self.at[0], rect[1] - 1.6)
                vp = self.val_at or (self.at[0], rect[3] + 1.6)
            out.append(("Reference", ref_txt, rp, angle, None, False))
            out.append(("Value", val_txt, vp, angle, None, self.hide_value))
            return out
        for name, txt in (("Reference", ref_txt), ("Value", val_txt)):
            prop = self.sym.props.get(name)
            pat = find1(prop, "at") if prop else None
            lx, ly = (float(pat[1]), float(pat[2])) if pat else (0.0, 0.0)
            pos = self._abs(lx, ly)
            just = None
            if self.rot == 0 and not self.mirror and prop is not None:
                eff = find1(prop, "effects")
                j = find1(eff, "justify") if eff else None
                if j:
                    just = [str(x) for x in j[1:]]
            out.append((name, txt, pos, angle, just, name == "Value" and self.hide_value))
        return out


class Schematic:
    def __init__(self, paper="A3", project=None, title="", rev="", company="", comments=()):
        self.paper = paper
        self.title = title
        self.rev = rev
        self.company = company
        self.comments = list(comments)
        self.parts = []
        self.nets = []          # (name, [(part, num)], trunk polylines, flag part)
        self.ncs = []
        self.notes = []
        self.rects = []
        self._flag_count = 0

    # ---------- building ----------
    def part(self, ref, lib_id, value, at, rot=0, unit=1, fields=None, footprint=None, dnp=False,
             ref_at=None, val_at=None, hide_value=False, mirror=False):
        p = Part(self, ref, lib_id, value, at, rot, unit, fields, footprint, dnp, ref_at, val_at, hide_value, mirror)
        self.parts.append(p)
        return p

    def net(self, name, pins, trunk=None, flag=None):
        pins = list(pins)
        fl = None
        if flag is not None:
            self._flag_count += 1
            fl = self.part("#FLG%02d" % self._flag_count, "power:PWR_FLAG", "PWR_FLAG", at=flag)
            pins.append((fl, "1"))
        if trunk and isinstance(trunk[0][0], (int, float)):
            trunk = [trunk]
        self.nets.append((name, pins, trunk or [], fl))

    def nc(self, part, *nums):
        for n in nums:
            self.ncs.append((part, n))

    def note(self, text, at, size=2.54, bold=False):
        self.notes.append((text, at, size, bold))

    def box(self, x0, y0, x1, y1):
        self.rects.append((x0, y0, x1, y1))

    def expected_nets(self):
        exp = {}
        for name, pins, _, _ in self.nets:
            nodes = set()
            for part, num in pins:
                if part.ref.startswith("#"):
                    continue
                for n in part.stacked(num):
                    nodes.add("%s.%s" % (part.ref, n))
            if nodes:
                exp[name] = sorted(nodes)
        return exp

    # ---------- routing ----------
    def _route_all(self):
        w, h = PAPER[self.paper]
        grid = Grid(w, h)
        net_of = {}
        for k, (name, pins, _, _) in enumerate(self.nets):
            for part, num in pins:
                for n in part.stacked(num):
                    key = (id(part), n)
                    if key in net_of and net_of[key] != k:
                        raise RouteError("%s.%s is in two nets: %s and %s" % (part.ref, n, self.nets[net_of[key]][0], name))
                    net_of[key] = k
        ncset = {(id(p), n) for p, n in self.ncs}
        for part in self.parts:
            rect = part.body_rect()
            if rect:
                grid.block_rect(*rect)
                grid.block_rect(rect[0] - G, rect[1] - G, rect[2] + G, rect[3] + G, hard=False, cost=1.0)
            for num, pin in part.pins.items():
                node = grid.node(*part.p(num))
                inward = part.inward(num)
                dx, dy = DIRS[inward]
                steps = int(round(pin.length / G))
                for k in range(1, steps + 1):
                    m = (node[0] + dx * k, node[1] + dy * k)
                    if grid.inside(m):
                        grid.blocked[m] = True
                net = net_of.get((id(part), num), -1)
                if net == -1 and (id(part), num) not in ncset and not part.ref.startswith("#"):
                    pass  # unconnected pin: blocks other nets (ERC will report it)
                grid.add_pin(node, net, inward)
            for name, txt, pos, angle, just, hidden in part.field_layout():
                if hidden:
                    continue
                wd = CHAR_W * len(txt)
                if angle == 90:
                    grid.block_rect(pos[0] - 0.8, pos[1] - wd / 2, pos[0] + 0.8, pos[1] + wd / 2, hard=False, cost=8.0)
                else:
                    x0 = pos[0] - wd / 2 if not just or "left" not in just and "right" not in just else (
                        pos[0] if "left" in just else pos[0] - wd)
                    grid.block_rect(x0, pos[1] - 0.8, x0 + wd, pos[1] + 0.8, hard=False, cost=8.0)
        for text, at, size, bold in self.notes:
            grid.block_rect(at[0], at[1] - size, at[0] + 0.85 * size * len(text.split("\n")[0]), at[1] + size * text.count("\n"),
                            hard=False, cost=8.0)
        # trunks first, so every net can hang its pins off its own spine
        for k, (name, pins, trunks, _) in enumerate(self.nets):
            for poly in trunks:
                try:
                    grid.commit_polyline(k, poly)
                except RouteError as e:
                    raise RouteError("trunk of %s: %s" % (name, e))
        for k, (name, pins, trunks, _) in enumerate(self.nets):
            nodes = []
            seen = set()
            for part, num in pins:
                n = grid.node(*part.p(num))
                if n in seen:
                    continue
                seen.add(n)
                nodes.append((n, part.outward(num), part.inward(num), "%s.%s" % (part.ref, num)))
            tree = {}
            for a, b in grid.edges.get(k, ()):
                tree[a] = None
                tree[b] = None
            todo = list(nodes)
            if not tree:
                if not todo:
                    continue
                first = todo.pop(0)
                tree[first[0]] = first[2]
            # pins that sit exactly on a trunk end are already connected
            for t in list(todo):
                if t[0] in tree:
                    tree[t[0]] = t[2]
                    todo.remove(t)
            while todo:
                todo.sort(key=lambda t: min(abs(t[0][0] - q[0]) + abs(t[0][1] - q[1]) for q in tree))
                n, outd, ind, label = todo.pop(0)
                targets = {}
                for q, req in tree.items():
                    if q in grid.pin_in and grid.pin_in[q][0] == k:
                        targets[q] = grid.pin_in[q][1] if not self._has_wire(grid, k, q) else None
                    else:
                        targets[q] = None
                for q in list(targets):
                    if q in grid.pin_in and self._has_wire(grid, k, q):
                        del targets[q]     # pins accept a single wire; branch off the wire instead
                try:
                    path = grid.route(k, n, outd, targets)
                except RouteError:
                    raise RouteError("cannot route %s pin %s" % (name, label))
                grid.commit_path(k, path)
                for q in path:
                    tree[q] = None
                tree[n] = ind
        for k in list(grid.edges):
            grid.prune_dangling(k)
        return grid

    @staticmethod
    def _has_wire(grid, net, node):
        return grid.hw[node] == net or grid.vw[node] == net

    # ---------- output ----------
    def write(self, path, date=None):
        grid = self._route_all()
        project = os.path.splitext(os.path.basename(path))[0]
        counter = [0]
        ns = uuid.uuid5(uuid.NAMESPACE_URL, "paraSustain/" + project)

        def uid():
            counter[0] += 1
            return str(uuid.uuid5(ns, str(counter[0])))

        root_uuid = uid()
        date = date or datetime.date.today().isoformat()
        doc = [S("kicad_sch"), [S("version"), 20260101], [S("generator"), "eeschema"],
               [S("generator_version"), "10.0"], [S("uuid"), root_uuid], [S("paper"), self.paper]]
        tb = [S("title_block"), [S("title"), self.title], [S("date"), date], [S("rev"), self.rev],
              [S("company"), self.company]]
        for i, c in enumerate(self.comments, 1):
            tb.append([S("comment"), i, c])
        doc.append(tb)
        libs = [S("lib_symbols")]
        done = set()
        for part in self.parts:
            if part.lib_id not in done:
                done.add(part.lib_id)
                libs.append(part.sym.sexp)
        doc.append(libs)

        for k in range(len(self.nets)):
            segs, juncs = grid.segments_and_junctions(k)
            for n in juncs:
                doc.append([S("junction"), [S("at"), n[0] * G, n[1] * G], [S("diameter"), 0],
                            [S("color"), 0, 0, 0, 0], [S("uuid"), uid()]])
        for part, num in self.ncs:
            x, y = part.p(num)
            doc.append([S("no_connect"), [S("at"), x, y], [S("uuid"), uid()]])
        for k in range(len(self.nets)):
            segs, _ = grid.segments_and_junctions(k)
            for a, b in segs:
                doc.append([S("wire"), [S("pts"), [S("xy"), a[0] * G, a[1] * G], [S("xy"), b[0] * G, b[1] * G]],
                            [S("stroke"), [S("width"), 0], [S("type"), S("default")]], [S("uuid"), uid()]])
        for x0, y0, x1, y1 in self.rects:
            doc.append([S("rectangle"), [S("start"), x0, y0], [S("end"), x1, y1],
                        [S("stroke"), [S("width"), 0.254], [S("type"), S("dash")]],
                        [S("fill"), [S("type"), S("none")]], [S("uuid"), uid()]])
        for text, at, size, bold in self.notes:
            font = [S("font"), [S("size"), size, size]]
            if bold:
                font.append([S("bold"), S("yes")])
            doc.append([S("text"), text, [S("exclude_from_sim"), S("no")], [S("at"), at[0], at[1], 0],
                        [S("effects"), font, [S("justify"), S("left"), S("bottom")]], [S("uuid"), uid()]])
        for part in self.parts:
            doc.append(self._instance(part, uid, root_uuid, project))
        doc.append([S("sheet_instances"), [S("path"), "/", [S("page"), "1"]]])
        doc.append([S("embedded_fonts"), S("no")])
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(dumps(doc) + "\n")
        import json
        with open(path + ".expected.json", "w", encoding="utf-8") as f:
            json.dump(self.expected_nets(), f, indent=1, sort_keys=True)
        return path

    def _instance(self, part, uid, root_uuid, project):
        sym = part.sym
        lib_flag = lambda k, d: (find1(sym.sexp, k)[1] if find1(sym.sexp, k) else d)  # noqa: E731
        inst = [S("symbol"), [S("lib_id"), part.lib_id], [S("at"), part.at[0], part.at[1], part.rot]]
        if part.mirror:
            inst.append([S("mirror"), S("y")])
        inst += [[S("unit"), part.unit], [S("body_style"), 1],
                [S("exclude_from_sim"), lib_flag("exclude_from_sim", S("no"))],
                [S("in_bom"), S("no") if part.dnp else lib_flag("in_bom", S("yes"))],
                [S("on_board"), lib_flag("on_board", S("yes"))],
                [S("in_pos_files"), S("no") if part.dnp else lib_flag("in_pos_files", S("yes"))],
                [S("dnp"), S("yes") if part.dnp else S("no")], [S("uuid"), uid()]]
        layout = {name: (txt, pos, ang, just, hid) for name, txt, pos, ang, just, hid in part.field_layout()}
        props = [("Reference", part.ref), ("Value", part.value), ("Footprint", part.footprint),
                 ("Datasheet", part.fields.pop("Datasheet", sym.prop("Datasheet"))),
                 ("Description", part.fields.pop("Description", sym.prop("Description")))]
        props += list(part.fields.items())
        for name, val in props:
            if name in layout:
                txt, pos, ang, just, hid = layout[name]
                eff = _font()
                if just:
                    eff.append([S("justify")] + [S(j) for j in just])
                if part.ref.startswith("#") and name == "Reference":
                    hid = True
                pr = [S("property"), name, val, [S("at"), pos[0], pos[1], ang]]
                if hid:
                    pr.append([S("hide"), S("yes")])
                pr += [[S("show_name"), S("no")], [S("do_not_autoplace"), S("no")], eff]
            else:
                pr = [S("property"), name, val, [S("at"), part.at[0], part.at[1], 0], [S("hide"), S("yes")],
                      [S("show_name"), S("no")], [S("do_not_autoplace"), S("no")], _font()]
            inst.append(pr)
        for num in sorted(part.pins, key=lambda s: (len(s), s)):
            inst.append([S("pin"), num, [S("uuid"), uid()]])
        inst.append([S("instances"), [S("project"), project,
                                      [S("path"), "/" + root_uuid, [S("reference"), part.ref], [S("unit"), part.unit]]]])
        return inst
