"""Grid router for schematic wires.

Rules it enforces (so KiCad connectivity equals the intended netlist):
  * wires only join at endpoints; a branch off an existing wire splits it and gets a junction
  * no wire runs collinear with, ends on, or bends on another net's wire
  * perpendicular crossings of different nets are allowed (no junction there)
  * wires never pass over pins; pins are entered/left only along their outward direction
  * symbol bodies and pin stubs are hard obstacles; field text is a soft obstacle
"""
import heapq
import numpy as np

G = 1.27
DIRS = [(1, 0), (-1, 0), (0, 1), (0, -1)]
OPP = {0: 1, 1: 0, 2: 3, 3: 2}
BEND = 6.0
CROSS = 4.0
HUG = 1.5


def dir_index(v):
    return DIRS.index((int(v[0]), int(v[1])))


class RouteError(Exception):
    pass


class Grid:
    def __init__(self, width_mm, height_mm):
        self.W = int(round(width_mm / G)) + 1
        self.H = int(round(height_mm / G)) + 1
        self.blocked = np.zeros((self.W, self.H), bool)
        self.soft = np.zeros((self.W, self.H), np.float32)
        self.owner = np.full((self.W, self.H), -1, np.int32)
        self.hw = np.full((self.W, self.H), -1, np.int32)
        self.vw = np.full((self.W, self.H), -1, np.int32)
        self.he = np.full((self.W, self.H), -1, np.int32)   # edge (i,j)-(i+1,j)
        self.ve = np.full((self.W, self.H), -1, np.int32)   # edge (i,j)-(i,j+1)
        self.reserve = np.full((self.W, self.H), -1, np.int32)   # pin approach corridors
        self.pin_in = {}        # node -> (net, inward dir index)
        self.edges = {}         # net -> set of ((i,j),(i,j)) normalized
        self.pins_of = {}       # net -> set of nodes

    # ---------- coordinates ----------
    @staticmethod
    def node(x, y):
        i, j = x / G, y / G
        ri, rj = int(round(i)), int(round(j))
        if abs(i - ri) > 1e-4 or abs(j - rj) > 1e-4:
            raise RouteError("point (%.4f, %.4f) is off the 1.27 mm grid" % (x, y))
        return ri, rj

    def inside(self, n):
        return 0 <= n[0] < self.W and 0 <= n[1] < self.H

    # ---------- obstacles ----------
    def block_rect(self, x0, y0, x1, y1, hard=True, cost=0.0):
        # nodes inside the rectangle, or within 0.1 grid of its edge (a wire may pass a body 1 grid away)
        i0, i1 = int(np.ceil(min(x0, x1) / G - 0.1)), int(np.floor(max(x0, x1) / G + 0.1))
        j0, j1 = int(np.ceil(min(y0, y1) / G - 0.1)), int(np.floor(max(y0, y1) / G + 0.1))
        i0, j0 = max(i0, 0), max(j0, 0)
        i1, j1 = min(i1, self.W - 1), min(j1, self.H - 1)
        if i1 < i0 or j1 < j0:
            return
        if hard:
            self.blocked[i0:i1 + 1, j0:j1 + 1] = True
        else:
            self.soft[i0:i1 + 1, j0:j1 + 1] += cost

    def add_pin(self, node, net, inward):
        """Register a pin connection point. net -1 means unconnected (blocks everything)."""
        cur = self.pin_in.get(node)
        if cur is not None and cur[0] != net:
            raise RouteError("two pins of different nets coincide at %s" % (node,))
        self.pin_in[node] = (net, inward)
        self.owner[node] = net if net >= 0 else -2
        if net >= 0:
            self.pins_of.setdefault(net, set()).add(node)
            dx, dy = DIRS[OPP[inward]]
            for k in (1, 2):
                m = (node[0] + dx * k, node[1] + dy * k)
                if not self.inside(m) or self.blocked[m]:
                    break
                cur = self.reserve[m]
                self.reserve[m] = net if cur in (-1, net) else -3

    # ---------- helpers ----------
    def edge_get(self, a, b):
        if a[1] == b[1]:
            i = min(a[0], b[0])
            return self.he[i, a[1]]
        j = min(a[1], b[1])
        return self.ve[a[0], j]

    def edge_set(self, a, b, net):
        if a[1] == b[1]:
            self.he[min(a[0], b[0]), a[1]] = net
            self.hw[a] = net
            self.hw[b] = net
        else:
            self.ve[a[0], min(a[1], b[1])] = net
            self.vw[a] = net
            self.vw[b] = net
        self.edges.setdefault(net, set()).add((min(a, b), max(a, b)))

    def foreign_wire(self, n, net):
        h, v = self.hw[n], self.vw[n]
        return (h != -1 and h != net) or (v != -1 and v != net)

    def own_nodes(self, net):
        nodes = set(self.pins_of.get(net, set())) if False else set()
        for a, b in self.edges.get(net, ()):
            nodes.add(a)
            nodes.add(b)
        return nodes

    # ---------- committing ----------
    def _pin_wire_crosses(self, n, rv, net, horizontal):
        """True if net rv (owner of the pin corridor at n) already runs straight through n,
        perpendicular to net's wire passing n in the given direction: passing n is then a crossing."""
        if self.owner[n] != -1:
            return False
        if horizontal:
            return self.vw[n] == rv and self.hw[n] in (-1, net)
        return self.hw[n] == rv and self.vw[n] in (-1, net)

    def commit_path(self, net, nodes):
        def straight_at(k):
            return 0 < k < len(nodes) - 1 and (
                (nodes[k - 1][0] == nodes[k][0] == nodes[k + 1][0]) or (nodes[k - 1][1] == nodes[k][1] == nodes[k + 1][1]))

        for k in range(len(nodes) - 1):
            a, b = nodes[k], nodes[k + 1]
            e = self.edge_get(a, b)
            if e != -1 and e != net:
                raise RouteError("wire of net %d overlaps net %d at %s-%s" % (net, e, a, b))
            for kk, n in ((k, a), (k + 1, b)):
                rv = self.reserve[n]
                if rv not in (-1, net) and n not in self.pin_in and not (
                        straight_at(kk) and self._pin_wire_crosses(n, rv, net, a[1] == b[1])):
                    raise RouteError("net %d runs through the approach of another net's pin at %s" % (net, n))
            self.edge_set(a, b, net)
        for k, n in enumerate(nodes):
            straight = straight_at(k)
            if self.owner[n] not in (-1, net):
                raise RouteError("net %d touches a node owned by %d at %s" % (net, self.owner[n], n))
            if not straight:
                self.owner[n] = net

    def commit_polyline(self, net, pts_mm):
        nodes = []
        pts = [self.node(x, y) for x, y in pts_mm]
        for k in range(len(pts) - 1):
            a, b = pts[k], pts[k + 1]
            if a[0] != b[0] and a[1] != b[1]:
                raise RouteError("polyline segment not orthogonal: %s -> %s" % (a, b))
            step = (int(np.sign(b[0] - a[0])), int(np.sign(b[1] - a[1])))
            n = a
            if not nodes:
                nodes.append(n)
            while n != b:
                n = (n[0] + step[0], n[1] + step[1])
                po = self.pin_in.get(n)
                if po is not None and po[0] != net:
                    raise RouteError("polyline for net %d runs over a foreign pin at %s" % (net, n))
                if self.blocked[n] and po is None:
                    raise RouteError("polyline for net %d runs through an obstacle at %s" % (net, n))
                nodes.append(n)
        self.commit_path(net, nodes)

    # ---------- search ----------
    def route(self, net, src, src_dir, targets, margin=12):
        """A* from pin node src (leaving along src_dir) to any node in targets {node: required arrival dir|None}."""
        tx = [t[0] for t in targets] + [src[0]]
        ty = [t[1] for t in targets] + [src[1]]
        for m in (margin, 40, 10000):
            win = (max(min(tx) - m, 0), max(min(ty) - m, 0), min(max(tx) + m, self.W - 1), min(max(ty) + m, self.H - 1))
            path = self._astar(net, src, src_dir, targets, win)
            if path:
                return path
        raise RouteError("no route for net %d from %s" % (net, src))

    def _astar(self, net, src, src_dir, targets, win):
        x0, y0, x1, y1 = win
        tminx = min(t[0] for t in targets)
        tmaxx = max(t[0] for t in targets)
        tminy = min(t[1] for t in targets)
        tmaxy = max(t[1] for t in targets)

        def h(n):
            dx = tminx - n[0] if n[0] < tminx else (n[0] - tmaxx if n[0] > tmaxx else 0)
            dy = tminy - n[1] if n[1] < tminy else (n[1] - tmaxy if n[1] > tmaxy else 0)
            return dx + dy

        blocked, owner, hw, vw, soft = self.blocked, self.owner, self.hw, self.vw, self.soft
        start = (src, src_dir)
        g = {start: 0.0}
        prev = {}
        pq = [(h(src), 0.0, src, src_dir)]
        while pq:
            f, gc, u, d = heapq.heappop(pq)
            if gc > g.get((u, d), 1e18):
                continue
            for nd, (dx, dy) in enumerate(DIRS):
                if u == src:
                    if nd != src_dir:
                        continue
                elif nd == OPP[d]:
                    continue
                bend = (nd != d)
                if bend and u != src:
                    if self.foreign_wire(u, net) or u in self.pin_in:
                        continue
                v = (u[0] + dx, u[1] + dy)
                if not (x0 <= v[0] <= x1 and y0 <= v[1] <= y1):
                    continue
                if self.edge_get(u, v) != -1:
                    continue
                horiz = nd < 2
                if v in targets:
                    req = targets[v]
                    if req is not None and req != nd:
                        continue
                    if self.foreign_wire(v, net):
                        continue
                    if (horiz and hw[v] == net and owner[v] != net) or (not horiz and vw[v] == net and owner[v] != net):
                        # arriving collinear into the interior of an own wire would overlap it
                        continue
                    prev[(v, nd)] = (u, d)
                    return self._unwind(prev, (v, nd), start)
                if blocked[v] or owner[v] != -1:
                    continue
                rv = self.reserve[v]
                if rv != -1 and rv != net:
                    continue
                if horiz:
                    if hw[v] != -1:
                        continue
                    crossing = vw[v] != -1
                else:
                    if vw[v] != -1:
                        continue
                    crossing = hw[v] != -1
                if crossing and (hw[v] == net or vw[v] == net):
                    continue
                cost = 1.0 + float(soft[v]) + (BEND if bend else 0.0) + (CROSS if crossing else 0.0)
                # keep a free track between parallel wires of different nets
                if horiz:
                    for oy in (-1, 1):
                        w = (v[0], v[1] + oy)
                        if 0 <= w[1] < self.H and hw[w] not in (-1, net):
                            cost += HUG
                else:
                    for ox in (-1, 1):
                        w = (v[0] + ox, v[1])
                        if 0 <= w[0] < self.W and vw[w] not in (-1, net):
                            cost += HUG
                ng = gc + cost
                if ng < g.get((v, nd), 1e18):
                    g[(v, nd)] = ng
                    prev[(v, nd)] = (u, d)
                    heapq.heappush(pq, (ng + h(v), ng, v, nd))
        return None

    @staticmethod
    def _unwind(prev, state, start):
        nodes = [state[0]]
        while state != start:
            state = prev[state]
            nodes.append(state[0])
        nodes.reverse()
        # drop consecutive duplicates (start state repeated)
        out = [nodes[0]]
        for n in nodes[1:]:
            if n != out[-1]:
                out.append(n)
        return out

    def prune_dangling(self, net):
        """Drop wire stubs that end on nothing (trunk overhangs): leaf edges whose end is not a pin."""
        edges = self.edges.get(net, set())
        pins = self.pins_of.get(net, set())
        while True:
            deg = {}
            for a, b in edges:
                deg[a] = deg.get(a, 0) + 1
                deg[b] = deg.get(b, 0) + 1
            leaves = {n for n, k in deg.items() if k == 1 and n not in pins}
            dead = {e for e in edges if e[0] in leaves or e[1] in leaves}
            if not dead:
                return
            edges -= dead
            for a, b in dead:
                if a[1] == b[1]:
                    self.he[a[0], a[1]] = -1
                else:
                    self.ve[a[0], a[1]] = -1
            for n in leaves:
                i, j = n
                if not ((i > 0 and self.he[i - 1, j] == net) or self.he[i, j] == net):
                    self.hw[n] = -1
                if not ((j > 0 and self.ve[i, j - 1] == net) or self.ve[i, j] == net):
                    self.vw[n] = -1

    # ---------- output ----------
    def segments_and_junctions(self, net):
        edges = self.edges.get(net, set())
        deg = {}
        hor = {}
        ver = {}
        for a, b in edges:
            deg[a] = deg.get(a, 0) + 1
            deg[b] = deg.get(b, 0) + 1
            if a[1] == b[1]:
                hor.setdefault(a, set()).add(b)
                hor.setdefault(b, set()).add(a)
            else:
                ver.setdefault(a, set()).add(b)
                ver.setdefault(b, set()).add(a)
        pins = self.pins_of.get(net, set())
        junctions = [n for n, k in deg.items() if k + (1 if n in pins else 0) >= 3]
        breaks = set(junctions) | pins

        def is_break(n, horizontal):
            if n in breaks:
                return True
            if horizontal:
                return len(hor.get(n, ())) != 2
            return len(ver.get(n, ())) != 2

        segs = []
        seen = set()
        for a, b in sorted(edges):
            if (a, b) in seen:
                continue
            horizontal = a[1] == b[1]
            # extend backwards from a and forwards from b along the same axis
            run = [a, b]
            step = (1, 0) if horizontal else (0, 1)
            while not is_break(run[0], horizontal):
                p = (run[0][0] - step[0], run[0][1] - step[1])
                if (min(p, run[0]), max(p, run[0])) not in edges:
                    break
                run.insert(0, p)
            while not is_break(run[-1], horizontal):
                n = (run[-1][0] + step[0], run[-1][1] + step[1])
                if (min(n, run[-1]), max(n, run[-1])) not in edges:
                    break
                run.append(n)
            for k in range(len(run) - 1):
                seen.add((min(run[k], run[k + 1]), max(run[k], run[k + 1])))
            segs.append((run[0], run[-1]))
        return segs, junctions
