"""Grid router for the paraSustain board: A* over F.Cu/B.Cu with through vias.

Clearance model: every copper item "claims" the grid cells whose centre lies closer to it than
half-width + clearance + margin of the track (or via) that would be placed there.  A cell is free for net n
when every claim on it belongs to n.  Distances are measured to the exact pad polygons, segments and
circles, and the margin covers the distance between any point of a routed line and its nearest grid centre,
so a path made of free cells keeps the clearance everywhere.

Plane nets (GND on In1, 3V3 on In2) are not routed as nets: each of their SMD pads gets a short stub to its
own via (or to an exposed pad / through-hole pad that already reaches the plane).
"""
import heapq
import math
import time

import numpy as np
import pcbnew

SQ2 = math.sqrt(2.0)
TURN = 0.05            # A* cost of a change of direction, in grid steps: breaks ties toward straight runs
CU = (pcbnew.F_Cu, pcbnew.B_Cu)


def _mm(v):
    return pcbnew.ToMM(v)


def d_seg(X, Y, x1, y1, x2, y2):
    dx, dy = x2 - x1, y2 - y1
    L2 = dx * dx + dy * dy
    if L2 <= 0:
        return np.hypot(X - x1, Y - y1)
    t = np.clip(((X - x1) * dx + (Y - y1) * dy) / L2, 0.0, 1.0)
    return np.hypot(x1 + t * dx - X, y1 + t * dy - Y)


def d_poly(X, Y, P):
    """Distance from cell centres to a closed polygon (0 inside)."""
    inside = np.zeros(X.shape, bool)
    d = np.full(X.shape, np.inf)
    n = len(P)
    for i in range(n):
        x1, y1 = P[i]
        x2, y2 = P[(i + 1) % n]
        np.minimum(d, d_seg(X, Y, x1, y1, x2, y2), out=d)
        if y1 != y2:
            c = (y1 > Y) != (y2 > Y)
            xint = x1 + (Y - y1) * (x2 - x1) / (y2 - y1)
            inside ^= c & (X < xint)
    d[inside] = 0.0
    return d


class Router:
    def __init__(self, board, grid=0.05, clearance=0.13, edge=0.3, via=(0.6, 0.3), widths=(0.2, 0.3),
                 log=print):
        self.b = board
        self.g = grid
        self.clr = clearance
        self.edge = edge
        self.via_d, self.via_drill = via
        self.log = log
        self.m = grid                                   # covers line-to-nearest-centre error (see docstring)
        self.knee_reach = 5 * grid                      # how far a dogleg's bend may sit off the searched path
        bb = board.GetBoardEdgesBoundingBox()
        self.x0, self.y0 = _mm(bb.GetLeft()), _mm(bb.GetTop())
        self.nx = int(round(_mm(bb.GetWidth()) / grid)) + 1
        self.ny = int(round(_mm(bb.GetHeight()) / grid)) + 1
        self.N = self.nx * self.ny
        self.half = {"s": widths[0] / 2, "p": widths[1] / 2, "v": self.via_d / 2}
        self.width = {"s": widths[0], "p": widths[1]}
        self.R = {k: h + clearance + self.m for k, h in self.half.items()}
        self.Rmax = max(self.R.values()) + 0.6
        shape = (2, self.ny, self.nx)
        self.stat = {k: np.full(shape, -1, np.int32) for k in self.half}
        self.dyn = {k: np.full(shape, -1, np.int32) for k in self.half}
        self.novia_stat = np.zeros((self.ny, self.nx), bool)
        self.novia_dyn = np.zeros((self.ny, self.nx), bool)
        self.tasks = {}            # key -> {"net": code, "items": [...], "cells": set()}
        self.pads = {}             # "REF.PAD#k" -> info
        self.net_pads = {}         # netcode -> [padkey]
        self.plane_static = {}     # netcode -> set of cells already on the plane (TH pads, fixed vias)
        self.fixed = []            # [(netcode, items)] hand-placed copper, see add_fixed
        self.fixed_groups = {}     # netcode -> [(padkeys, cells)] pads that fixed copper already joins
        self._static_claims()

    # ---- geometry helpers -------------------------------------------------------------------------------
    def cell(self, x, y):
        return int(round((y - self.y0) / self.g)) * self.nx + int(round((x - self.x0) / self.g))

    def xy(self, idx):
        r = idx % self.N
        return self.x0 + (r % self.nx) * self.g, self.y0 + (r // self.nx) * self.g

    def window(self, xa, ya, xb, yb, R):
        g = self.g
        ix0 = max(0, int(math.floor((xa - R - self.x0) / g)))
        ix1 = min(self.nx - 1, int(math.ceil((xb + R - self.x0) / g)))
        iy0 = max(0, int(math.floor((ya - R - self.y0) / g)))
        iy1 = min(self.ny - 1, int(math.ceil((yb + R - self.y0) / g)))
        X, Y = np.meshgrid(self.x0 + np.arange(ix0, ix1 + 1) * g, self.y0 + np.arange(iy0, iy1 + 1) * g)
        return (slice(iy0, iy1 + 1), slice(ix0, ix1 + 1)), X, Y

    @staticmethod
    def _mark(arr, sl, mask, net):
        sub = arr[sl]
        cur = sub[mask]
        sub[mask] = np.where((cur == -1) | (cur == net), net, -2)

    def _claim(self, maps, L, sl, d, net):
        for k, R in self.R.items():
            self._mark(maps[k][L], sl, d < R, net)

    # ---- static obstacles: board edge and pads ----------------------------------------------------------
    def _static_claims(self):
        X, Y = np.meshgrid(self.x0 + np.arange(self.nx) * self.g, self.y0 + np.arange(self.ny) * self.g)
        dedge = np.full(X.shape, np.inf)
        for s in self.b.GetDrawings():
            if s.GetLayer() != pcbnew.Edge_Cuts or s.GetClass() != "PCB_SHAPE":
                continue
            if s.GetShape() == pcbnew.SHAPE_T_ARC:
                pts = [s.GetStart(), s.GetArcMid(), s.GetEnd()]
                c, r = s.GetCenter(), _mm(s.GetRadius())
                a0 = math.atan2(_mm(pts[0].y - c.y), _mm(pts[0].x - c.x))
                a1 = math.atan2(_mm(pts[2].y - c.y), _mm(pts[2].x - c.x))
                am = math.atan2(_mm(pts[1].y - c.y), _mm(pts[1].x - c.x))
                span = (a1 - a0) % (2 * math.pi)
                if (am - a0) % (2 * math.pi) > span:
                    span -= 2 * math.pi
                poly = [(_mm(c.x) + r * math.cos(a0 + span * i / 16), _mm(c.y) + r * math.sin(a0 + span * i / 16))
                        for i in range(17)]
                for (x1, y1), (x2, y2) in zip(poly, poly[1:]):
                    np.minimum(dedge, d_seg(X, Y, x1, y1, x2, y2), out=dedge)
            elif s.GetShape() == pcbnew.SHAPE_T_SEGMENT:
                a, e = s.GetStart(), s.GetEnd()
                np.minimum(dedge, d_seg(X, Y, _mm(a.x), _mm(a.y), _mm(e.x), _mm(e.y)), out=dedge)
            elif s.GetShape() == pcbnew.SHAPE_T_RECT:
                a, e = s.GetStart(), s.GetEnd()
                xa, ya, xb, yb = _mm(a.x), _mm(a.y), _mm(e.x), _mm(e.y)
                for (x1, y1), (x2, y2) in (((xa, ya), (xb, ya)), ((xb, ya), (xb, yb)), ((xb, yb), (xa, yb)),
                                           ((xa, yb), (xa, ya))):
                    np.minimum(dedge, d_seg(X, Y, x1, y1, x2, y2), out=dedge)
        for k in self.half:
            band = dedge < self.edge + self.half[k] + self.m
            for L in (0, 1):
                self.stat[k][L][band] = -2
        self.novia_stat |= dedge < self.edge + self.half["v"] + self.m

        # keep-out rule areas: no track (and/or via) copper may touch them
        for z in self.b.Zones():
            if not z.GetIsRuleArea():
                continue
            ol = z.Outline().Outline(0)
            P = [(_mm(ol.CPoint(i).x), _mm(ol.CPoint(i).y)) for i in range(ol.PointCount())]
            xs, ys = [p[0] for p in P], [p[1] for p in P]
            sl, X, Y = self.window(min(xs), min(ys), max(xs), max(ys), self.Rmax)
            d = d_poly(X, Y, P)
            for L, layer in enumerate(CU):
                if not z.IsOnLayer(layer):
                    continue
                if z.GetDoNotAllowTracks():
                    for k in ("s", "p"):
                        self.stat[k][L][sl][d < self.half[k] + self.m] = -2
                if z.GetDoNotAllowVias():
                    self.novia_stat[sl] |= d < self.half["v"] + self.m

        for fp in self.b.GetFootprints():
            for pad in fp.Pads():
                if not pad.IsOnCopperLayer():
                    continue
                net = pad.GetNetCode() if pad.GetNetCode() > 0 else -2
                layers = [i for i, L in enumerate(CU) if pad.IsOnLayer(L)]
                key = "%s.%s#%d" % (fp.GetReference(), pad.GetNumber(), len(self.pads))
                info = {"key": key, "ref": fp.GetReference(), "num": pad.GetNumber(), "net": net,
                        "layers": layers, "cells": [], "pad": pad,
                        "center": (_mm(pad.GetPosition().x), _mm(pad.GetPosition().y)),
                        "th": pad.GetAttribute() == pcbnew.PAD_ATTRIB_PTH}
                for L in layers:
                    ps = pad.GetEffectivePolygon(CU[L], pcbnew.ERROR_INSIDE)
                    ol = ps.Outline(0)
                    P = [(_mm(ol.CPoint(i).x), _mm(ol.CPoint(i).y)) for i in range(ol.PointCount())]
                    xs, ys = [p[0] for p in P], [p[1] for p in P]
                    sl, X, Y = self.window(min(xs), min(ys), max(xs), max(ys), self.Rmax)
                    d = d_poly(X, Y, P)
                    self._claim(self.stat, L, sl, d, net)
                    self.novia_stat[sl] |= d < self.half["v"] + self.clr + self.m
                    iy, ix = np.nonzero(d == 0)
                    base = L * self.N
                    info["cells"] += [base + (sl[0].start + a) * self.nx + sl[1].start + c for a, c in zip(iy, ix)]
                self.pads[key] = info
                if net > 0:
                    self.net_pads.setdefault(net, []).append(key)
                    if info["th"]:
                        self.plane_static.setdefault(net, set()).update(info["cells"])

    # ---- dynamic copper ------------------------------------------------------------------------------------
    def _claim_item(self, it, net, static=False):
        maps, novia = (self.stat, self.novia_stat) if static else (self.dyn, self.novia_dyn)
        if it[0] == "seg":
            _, L, x1, y1, x2, y2, w = it
            sl, X, Y = self.window(min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2), self.Rmax)
            self._claim(maps, L, sl, d_seg(X, Y, x1, y1, x2, y2) - w / 2, net)
        else:
            _, x, y = it
            sl, X, Y = self.window(x, y, x, y, self.Rmax)
            d = np.hypot(X - x, Y - y)
            for L in (0, 1):
                self._claim(maps, L, sl, d - self.via_d / 2, net)
            # hole-to-hole spacing applies to vias of the same net too
            novia[sl] |= d < self.via_drill + 0.25 + self.m

    def add_fixed(self, net, items, padkeys=(), plane=False):
        """Hand-placed copper: a static obstacle for every other net, never ripped, written by commit().
        On a plane net its vias (and the pads it serves) count as plane copper for fan-outs."""
        for it in items:
            self._claim_item(it, net, static=True)
        cells = self.item_cells(items)
        if plane:
            vias = [c for it in items if it[0] == "via" for c in (self.cell(it[1], it[2]),
                                                                    self.cell(it[1], it[2]) + self.N)]
            self.plane_static.setdefault(net, set()).update(
                vias + [c for p in padkeys for c in self.pads[p]["cells"]])
        self.fixed.append((net, items))
        self.fixed_groups.setdefault(net, []).append((set(padkeys), cells))

    def _rebuild_dyn(self):
        for k in self.dyn:
            self.dyn[k].fill(-1)
        self.novia_dyn.fill(False)
        for t in self.tasks.values():
            for it in t["items"]:
                self._claim_item(it, t["net"])

    def add_task(self, key, net, items, cells):
        self.tasks[key] = {"net": net, "items": items, "cells": set(cells)}
        for it in items:
            self._claim_item(it, net)

    def rip(self, keys):
        for k in keys:
            self.tasks.pop(k, None)
        self._rebuild_dyn()

    # ---- search ------------------------------------------------------------------------------------------
    def _free(self, net, k, use_dyn=True):
        st = self.stat[k]
        f = (st == -1) | (st == net)
        if use_dyn:
            dy = self.dyn[k]
            f &= (dy == -1) | (dy == net)
        return f

    def masks(self, net, k, use_dyn=True):
        f = self._free(net, k, use_dyn)
        fv = self._free(net, "v", use_dyn)
        vok = fv[0] & fv[1] & ~self.novia_stat
        pen = penv = None
        if use_dyn:
            vok &= ~self.novia_dyn
        else:
            dy = self.dyn[k]
            pen = (((dy != -1) & (dy != net)).reshape(-1)).tobytes()
            dv = self.dyn["v"]
            penv = ((((dv != -1) & (dv != net)).any(axis=0)) | self.novia_dyn).reshape(-1).tobytes()
        return f.reshape(-1).tobytes(), vok.reshape(-1).tobytes(), pen, penv

    def blocked_cells(self, path, pen, penv):
        """Cells of a penalised path that run over other nets' copper or put a via where one may not go."""
        if pen is None:
            return []
        out = [u for u in path if pen[u]]
        for a, b in zip(path, path[1:]):
            if abs(a - b) == self.N and penv[a % self.N]:
                out.append(a)
        return out

    def astar(self, F, V, sources, targets=None, goal=None, via_goal=False, max_exp=400000, via_cost=16.0,
              pen=None, penv=None, pen_cost=40.0):
        N, nx = self.N, self.nx
        if goal is not None:
            gx, gy = goal

            def h(v):
                r = v % N
                dx = abs(r % nx - gx)
                dy = abs(r // nx - gy)
                return 1.001 * (dx + dy + (SQ2 - 2.0) * min(dx, dy))
        else:
            def h(v):
                return 0.0
        gs = {}
        came = {}
        heap = []
        for s in sources:
            if F[s]:
                gs[s] = 0.0
                came[s] = -1
                heap.append((h(s), 0.0, s))
        heapq.heapify(heap)
        nbr = ((1, 1.0), (-1, 1.0), (nx, 1.0), (-nx, 1.0), (nx + 1, SQ2), (nx - 1, SQ2), (1 - nx, SQ2), (-1 - nx, SQ2))
        exp = 0
        hit = None
        while heap:
            _, gc, u = heapq.heappop(heap)
            if gc > gs.get(u, 1e18):
                continue
            base = u - N if u >= N else u
            if (targets is not None and u in targets) or (via_goal and V[base] and gc > 0):
                hit = u
                break
            exp += 1
            if exp > max_exp:
                break
            pd = u - came[u] if came[u] != -1 else 0
            for d, c in nbr:
                v = u + d
                if not F[v]:
                    continue
                ng = gc + c + (TURN if d != pd else 0.0)     # equal-length paths: the one with fewer bends
                if pen is not None and pen[v]:
                    ng += pen_cost
                if ng < gs.get(v, 1e18):
                    gs[v] = ng
                    came[v] = u
                    heapq.heappush(heap, (ng + h(v), ng, v))
            if V[base] and not via_goal:
                v = base + N if u < N else base
                if F[v]:
                    ng = gc + via_cost
                    if penv is not None and penv[base]:
                        ng += pen_cost
                    if ng < gs.get(v, 1e18):
                        gs[v] = ng
                        came[v] = u
                        heapq.heappush(heap, (ng + h(v), ng, v))
        if hit is None:
            return None, exp
        path = []
        u = hit
        while u != -1:
            path.append(u)
            u = came[u]
        return path[::-1], exp

    # ---- path -> copper -----------------------------------------------------------------------------------
    def _line_free(self, F, L, a, b):
        (xa, ya), (xb, yb) = a, b
        n = max(1, int(math.hypot(xb - xa, yb - ya) / (self.g / 2)))
        base = L * self.N
        for i in range(n + 1):
            x = xa + (xb - xa) * i / n
            y = ya + (yb - ya) * i / n
            if not F[base + self.cell(x, y)]:
                return False
        return True

    def _dogleg(self, F, L, a, b, near):
        """Free copper from grid centre a to grid centre b at 0/45/90 degrees only: one segment if a-b already runs
        that way, else a 45-degree leg and a straight one (diagonal first, or straight first).  The bend must lie
        within knee_reach of `near` (the path points it replaces): a bend far off the planned path would take
        space that later nets were counting on.  Returns the points after a, or None."""
        (xa, ya), (xb, yb) = a, b
        dx, dy = xb - xa, yb - ya
        ax, ay = abs(dx), abs(dy)
        e = self.g * 1e-3
        if ax < e or ay < e or abs(ax - ay) < e:
            return [b] if self._line_free(F, L, a, b) else None
        d = min(ax, ay)
        ddx, ddy = math.copysign(d, dx), math.copysign(d, dy)
        knees = []
        for kx, ky in ((xa + ddx, ya + ddy), (xb - ddx, yb - ddy)):
            off = float(np.min(np.hypot(near[:, 0] - kx, near[:, 1] - ky)))
            if off <= self.knee_reach:
                knees.append((off, (kx, ky)))
        for _off, knee in sorted(knees):
            if self._line_free(F, L, a, knee) and self._line_free(F, L, knee, b):
                return [knee, b]
        return None

    @staticmethod
    def _merge(segs):
        """Join consecutive segments that continue in the same direction."""
        out = []
        for s in segs:
            if out:
                p = out[-1]
                ux, uy, vx, vy = p[4] - p[2], p[5] - p[3], s[4] - s[2], s[5] - s[3]
                if (p[4], p[5]) == (s[2], s[3]) and abs(ux * vy - uy * vx) < 1e-9 and ux * vx + uy * vy > 0:
                    out[-1] = p[:4] + (s[4], s[5], p[6])
                    continue
            out.append(s)
        return out

    def to_items(self, path, F, width):
        """Grid path -> list of ('seg', L, x1, y1, x2, y2, w) / ('via', x, y), plus centreline cells.
        Every segment runs at 0, 45 or 90 degrees: the 8-neighbour grid path already does, and the shortcuts
        that straighten it are doglegs of one straight and one 45-degree leg."""
        runs = []
        for u in path:
            L = 1 if u >= self.N else 0
            if runs and runs[-1][0] == L:
                runs[-1][1].append(u)
            else:
                runs.append((L, [u]))
        items = []
        for i, (L, us) in enumerate(runs):
            pts = [self.xy(u) for u in us]
            P = np.array(pts)
            if i > 0:
                items.append(("via", pts[0][0], pts[0][1]))
            # greedy pulling: from pts[k], the farthest path point a free dogleg still reaches
            segs, k = [], 0
            while k < len(pts) - 1:
                j, best = k + 1, [pts[k + 1]]
                while j + 1 < len(pts):
                    nxt = self._dogleg(F, L, pts[k], pts[j + 1], P[k:j + 2])
                    if nxt is None:
                        break
                    j, best = j + 1, nxt
                prev = pts[k]
                for q in best:
                    segs.append(("seg", L, prev[0], prev[1], q[0], q[1], width))
                    prev = q
                k = j
            items += self._merge(segs)
        return [it for it in items if it[0] == "via" or (it[2], it[3]) != (it[4], it[5])], self.item_cells(items)

    def item_cells(self, items):
        """Grid cells under the centre lines of tracks and at vias (both layers)."""
        cells = []
        for it in items:
            if it[0] == "seg":
                _, L, x1, y1, x2, y2, _w = it
                n = max(1, int(round(max(abs(x2 - x1), abs(y2 - y1)) / self.g)))   # 0/45/90: on grid centres
                cells += [L * self.N + self.cell(x1 + (x2 - x1) * t / n, y1 + (y2 - y1) * t / n) for t in range(n + 1)]
            else:
                c = self.cell(it[1], it[2])
                cells += [c, c + self.N]
        return cells

    # ---- tasks -----------------------------------------------------------------------------------------------
    def route_net(self, key, net, kinds=("s",), use_dyn=True, big=False):
        """Connect every pad of `net`.  Returns (ok, path cells that crossed other nets' copper)."""
        padkeys = self.net_pads.get(net, [])
        if len(padkeys) < 2:
            return True, []
        groups = self.fixed_groups.get(net, [])
        for k in kinds:
            F, V, pen, penv = self.masks(net, k, use_dyn)
            order = sorted(padkeys, key=lambda p: self.pads[p]["center"])
            tree, joined = set(), set()

            def join(p):
                # a pad brings along every pad (and the copper) that fixed copper already ties it to
                grp = [g for g in groups if p in g[0]]
                for q in set([p]).union(*[g[0] for g in grp]):
                    joined.add(q)
                    tree.update(c for c in self.pads[q]["cells"] if F[c])
                for g in grp:
                    tree.update(c for c in g[1] if F[c])

            join(order[0])
            todo = [p for p in order if p not in joined]
            items, cells, blocked = [], [], []
            ok = bool(tree)
            while ok and todo:
                tx = np.array([self.xy(c)[0] for c in tree])
                ty = np.array([self.xy(c)[1] for c in tree])
                todo.sort(key=lambda p: float(np.min(np.hypot(tx - self.pads[p]["center"][0],
                                                              ty - self.pads[p]["center"][1]))))
                tgt = todo[0]
                tcells = set(c for c in self.pads[tgt]["cells"] if F[c])
                if not tcells:
                    ok = False
                    break
                if tree & tcells:
                    join(tgt)
                    todo = [p for p in todo if p not in joined]
                    continue
                cx, cy = self.pads[tgt]["center"]
                goal = (int(round((cx - self.x0) / self.g)), int(round((cy - self.y0) / self.g)))
                # the retry through other nets' copper (use_dyn False) picks the nets to rip up: give it room
                path, _ = self.astar(F, V, tree, targets=tcells, goal=goal, pen=pen, penv=penv,
                                     max_exp=400000 if use_dyn and not big else 2000000)
                if path is None:
                    ok = False
                    break
                blocked += self.blocked_cells(path, pen, penv)
                its, cs = self.to_items(path, F, self.width[k])
                items += its
                cells += cs
                tree |= set(cs)
                join(tgt)
                todo = [p for p in todo if p not in joined]
            if ok:
                if use_dyn:
                    self.add_task(key, net, items, cells)
                return True, blocked
        return False, []

    def fanout(self, key, padkey, use_dyn=True):
        """Stub + via from a plane-net SMD pad (or a stub onto copper already on the plane)."""
        p = self.pads[padkey]
        net = p["net"]
        for k in ("p", "s"):
            F, V, pen, penv = self.masks(net, k, use_dyn)
            src = [c for c in p["cells"] if F[c]]
            if not src:
                continue
            targets = set(self.plane_static.get(net, ())) | set(self.plane_dyn.get(net, ()))
            targets -= set(p["cells"])
            path, _ = self.astar(F, V, src, targets=targets or None, via_goal=True, max_exp=60000, pen=pen,
                                 penv=penv)
            if path is None:
                continue
            blocked = self.blocked_cells(path, pen, penv)
            if pen is not None and penv[path[-1] % self.N]:
                blocked.append(path[-1])
            end = path[-1]
            its, cs = self.to_items(path, F, self.width[k])
            if end not in targets:
                x, y = self.xy(end)
                its.append(("via", x, y))
                cs += [end % self.N, end % self.N + self.N]
            if use_dyn:
                self.add_task(key, net, its, cs)
                if end in targets and end not in self.plane_static.get(net, ()):
                    # no via of its own: it reaches the plane only through these fan-outs' copper
                    self.tasks[key]["deps"] = {k for k, t in self.tasks.items()
                                               if k != key and t.get("plane") and t["net"] == net and end in t["cells"]}
            return True, blocked
        return False, []

    def rip_with_dependents(self, keys):
        """Rip `keys` and, transitively, every fan-out whose only way to the plane was their copper.
        Returns every key ripped."""
        gone = set(keys)
        while True:
            more = {k for k, t in self.tasks.items() if k not in gone and t.get("deps") and t["deps"] <= gone}
            if not more:
                break
            gone |= more
        self.rip(gone)
        self._refresh_plane()
        return gone

    def owners_near(self, cells, net):
        """Task keys whose copper lies within reach of the given cells (other nets only)."""
        if not cells:
            return set()
        pts = np.array([self.xy(c) for c in cells])
        lay = np.array([1 if c >= self.N else 0 for c in cells])
        hit = set()
        R = max(self.R.values()) + 0.35
        for key, t in self.tasks.items():
            if t["net"] == net:
                continue
            for it in t["items"]:
                if it[0] == "seg":
                    _, L, x1, y1, x2, y2, w = it
                    sel = lay == L
                    if sel.any() and np.min(d_seg(pts[sel, 0], pts[sel, 1], x1, y1, x2, y2)) < R:
                        hit.add(key)
                        break
                else:
                    if np.min(np.hypot(pts[:, 0] - it[1], pts[:, 1] - it[2])) < R + 0.3:
                        hit.add(key)
                        break
        return hit

    # ---- whole-board driver -----------------------------------------------------------------------------
    def run(self, tasks, max_rounds=200, max_rips=6):
        """tasks: ordered list of (key, kind, arg, net, kinds).  kind 'net' or 'fan'."""
        self.plane_dyn = {}
        spec = {t[0]: t for t in tasks}
        queue = list(spec)
        ripped = {}
        failed = []
        rounds = 0
        t0 = time.time()
        while queue:
            key = queue.pop(0)
            _, kind, arg, net, kinds = spec[key]
            ok = self._do(kind, key, arg, net, kinds, True)[0]
            if ok:
                continue
            rounds += 1
            if rounds > max_rounds or ripped.get(key, 0) >= max_rips:
                self.log("  give up %s (rounds %d, ripped %d)" % (key, rounds, ripped.get(key, 0)))
                failed.append(key)
                continue
            # find who is in the way, rip them, route this one, then requeue the victims
            ok2, blocked = self._do(kind, key, arg, net, kinds, False)
            if ok2 and not blocked and kind == "net":
                # a path clear of every other net exists: the first search only ran out of room
                self.log("  retry %s with a larger search (its path crosses no other net)" % key)
                if self._do(kind, key, arg, net, kinds, True, big=True)[0]:
                    continue
            near = self.owners_near(blocked, net) if ok2 else set()
            victims = {v for v in near if ripped.get(v, 0) < max_rips}
            if not victims:
                self.log("  give up %s (%s; %d blocked cells, in the way: %s)" % (
                    key, "no victims" if ok2 else "no path even through other nets", len(blocked),
                    sorted((v, ripped.get(v, 0)) for v in near)))
                failed.append(key)
                continue
            self.log("  rip %s for %s" % (sorted(victims), key))
            victims = self.rip_with_dependents(victims)
            for v in victims:
                ripped[v] = ripped.get(v, 0) + 1
            ripped[key] = ripped.get(key, 0) + 1
            queue = [key] + queue + sorted(victims, key=lambda v: list(spec).index(v))
        self.log("routed in %.0f s, failed: %s" % (time.time() - t0, failed))
        return failed

    def _refresh_plane(self):
        self.plane_dyn = {}
        for t in self.tasks.values():
            if t.get("plane"):
                self.plane_dyn.setdefault(t["net"], set()).update(t["cells"])

    def _do(self, kind, key, arg, net, kinds, use_dyn, big=False):
        if kind == "net":
            return self.route_net(key, net, kinds, use_dyn, big)
        if kind == "fan":
            r = self.fanout(key, arg, use_dyn)
            if r[0] and use_dyn:
                self.tasks[key]["plane"] = True
                self._refresh_plane()
            return r
        raise ValueError(kind)

    def commit(self):
        """Write tracks and vias (fixed copper first) to the board."""
        nets = self.b.GetNetsByNetcode()
        n_seg = n_via = 0
        for net, items in self.fixed + [(t["net"], t["items"]) for t in self.tasks.values()]:
            ni = nets[net]
            for it in items:
                if it[0] == "seg":
                    _, L, x1, y1, x2, y2, w = it
                    tr = pcbnew.PCB_TRACK(self.b)
                    tr.SetStart(pcbnew.VECTOR2I(pcbnew.FromMM(float(x1)), pcbnew.FromMM(float(y1))))
                    tr.SetEnd(pcbnew.VECTOR2I(pcbnew.FromMM(float(x2)), pcbnew.FromMM(float(y2))))
                    tr.SetWidth(pcbnew.FromMM(float(w)))
                    tr.SetLayer(CU[L])
                    tr.SetNet(ni)
                    self.b.Add(tr)
                    n_seg += 1
                else:
                    v = pcbnew.PCB_VIA(self.b)
                    v.SetViaType(pcbnew.VIATYPE_THROUGH)
                    v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
                    v.SetPosition(pcbnew.VECTOR2I(pcbnew.FromMM(float(it[1])), pcbnew.FromMM(float(it[2]))))
                    v.SetWidth(pcbnew.FromMM(self.via_d))
                    v.SetDrill(pcbnew.FromMM(self.via_drill))
                    v.SetNet(ni)
                    self.b.Add(v)
                    n_via += 1
        return n_seg, n_via


def route(board, nets_order, plane_nets, power_nets=(), fixed=(), early=(), grid=0.05, log=print, **kw):
    """Route `nets_order` (net names) and fan out the SMD pads of `plane_nets` ({name: layer}).
    fixed: [(net name, items, ["REF.NUM", ...])] hand-placed copper, items as in Router.to_items (mm, board
    coordinates); the listed pads are served by it and get no fan-out.  A net whose pads the fixed copper
    already joins should be left out of `nets_order`.
    Returns {"failed": [...], "segments": n, "vias": n}."""
    r = Router(board, grid=grid, log=log, **kw)
    code = {ni.GetNetname(): c for c, ni in board.GetNetsByNetcode().items() if c > 0}
    fixed_pads = set()
    for name, items, padrefs in fixed:
        keys = [k for k in r.net_pads.get(code[name], []) if k.split("#")[0] in padrefs]
        r.add_fixed(code[name], items, keys, plane=name in plane_nets)
        fixed_pads.update(keys)
    tasks = []
    for name in [n for n in nets_order if n in early]:
        kinds = ("p", "s") if name in power_nets else ("s",)
        tasks.append(("net:" + name, "net", None, code[name], kinds))
    for name in plane_nets:
        net = code.get(name)
        for pk in r.net_pads.get(net, []):
            p = r.pads[pk]
            if p["th"] or pk in fixed_pads:
                continue
            tasks.append(("fan:" + pk, "fan", pk, net, ()))
    for name in [n for n in nets_order if n not in early]:
        kinds = ("p", "s") if name in power_nets else ("s",)
        tasks.append(("net:" + name, "net", None, code[name], kinds))
    failed = r.run(tasks)
    n_seg, n_via = r.commit()
    return {"failed": failed, "segments": n_seg, "vias": n_via, "router": r}


def usb_pair(fps, roles, w=0.2, wp=0.3):
    """Hand route of the USB-C receptacle's data pair and VBUS pads, as `route(fixed=...)` entries.

    The receptacle's pad row reads D+ D- D+ D- (B6 A7 A6 B7) and U8 (USBLC6, rotated 270) has D+ on its left
    column and D- on its right, with R46/R47 to its left.  D+ stays on F.Cu: both receptacle pads drop into a
    short bar under the row, which runs down U8's left column (pins 3-4) and on to R46.  D- leaves A7 through
    a via just below the row, crosses on B.Cu to a via under U8 between its pin rows (B7 comes straight down
    onto the right column, pins 1-6) and on to a via that feeds R47.  U8's GND pin gets its plane via in the
    gap the bar leaves.  The two VBUS pad pairs each drop a via behind the row and are joined on B.Cu under
    the row (F.Cu in front of the row is under the grounded shell, see build_pcb.usb_shell_keepout); the router takes
    VBUS on from either via.  Offsets are fitted to the placement in build_pcb (every gap >= 0.13 mm)."""
    J, U = fps["J6"], fps["U8"]

    def c(fp, num):
        q = fp.FindPadByNumber(num).GetPosition()
        return _mm(q.x), _mm(q.y)

    b6, a7, a6, b7 = (c(J, n) for n in ("B6", "A7", "A6", "B7"))
    jb = _mm(J.FindPadByNumber("A6").GetBoundingBox().GetBottom())      # inner edge of the pad row
    u = {n: c(U, n) for n in "123456"}
    r46, r47 = c(fps["R46"], "2"), c(fps["R47"], "2")

    def seg(L, p, q):
        return ("seg", L, p[0], p[1], q[0], q[1], w)

    # D+ : bar under the row, then U8's left column, then R46
    xl, xr, yj = b6[0] - 0.05, a6[0] + 0.05, jb + 0.93
    top3 = (u["3"][0], yj + (xl - u["3"][0]))
    yr = r46[1] + 0.1
    dp = [seg(0, (xl, b6[1]), (xl, yj)), seg(0, (xr, a6[1]), (xr, yj)), seg(0, (xl, yj), (xr, yj)),
          seg(0, (xl, yj), top3), seg(0, top3, (u["3"][0], u["4"][1])), seg(0, (u["3"][0], yr), (r46[0], yr))]
    # D- : A7 via -> B.Cu -> via at pin 1 -> B.Cu -> via feeding R47; B7 onto U8's right column
    v1 = (a7[0], jb + 0.33)
    v2 = (u["1"][0], (u["1"][1] + u["6"][1]) / 2)          # under the package, on the pin 1-6 link
    v3 = (r47[0] + 1.29, r47[1])
    ydn = u["1"][1] - 1.36
    knee = (u["1"][0], ydn + (b7[0] - u["1"][0]))
    jog = (v2[0], v1[1] + (v2[0] - v1[0]))                 # B.Cu clears the GND via below
    bend = (v3[0] + math.copysign(abs(v2[1] - v3[1]), v2[0] - v3[0]), v2[1])   # straight, then 45 deg into v3
    dm = [seg(0, a7, v1), ("via",) + v1, seg(1, v1, jog), seg(1, jog, v2), ("via",) + v2, seg(1, v2, bend),
          seg(1, bend, v3), ("via",) + v3, seg(0, v3, r47),
          seg(0, b7, (b7[0], ydn)), seg(0, (b7[0], ydn), knee), seg(0, knee, (u["1"][0], u["6"][1]))]
    # U8 GND pin -> plane via between the D+ bar and the package
    g = (u["2"][0], jb + 1.63)
    gnd = [seg(0, u["2"], g), ("via",) + g]
    # VBUS: a via behind each pad pair, joined on B.Cu under the pad row (clear of the D- via)
    a9, a4 = c(J, "A9"), c(J, "A4")
    vl, vr = (a9[0], jb + 0.53), (a4[0], jb + 0.53)
    yb = a9[1]

    def segp(L, p, q):
        return ("seg", L, p[0], p[1], q[0], q[1], wp)

    vbus = [segp(0, a9, vl), ("via",) + vl, segp(0, a4, vr), ("via",) + vr,
            segp(1, vl, (vl[0], yb)), segp(1, (vl[0], yb), (vr[0], yb)), segp(1, (vr[0], yb), vr)]
    net = lambda n: J.FindPadByNumber(n).GetNetname()      # noqa: E731
    return [(net("A6"), dp, ["J6.A6", "J6.B6", "U8.3", "U8.4", "R46.2"]),
            (net("A7"), dm, ["J6.A7", "J6.B7", "U8.1", "U8.6", "R47.2"]),
            (net("A9"), vbus, ["J6.A9", "J6.B4", "J6.A4", "J6.B9"]),
            (roles["GND"], gnd, ["U8.2"])]


def route_board(board, roles, log=print):
    """paraSustain: GND on In1, 3V3 on In2, vias in the exposed pads, every other net routed."""
    nb = board.GetNetsByNetcode()
    pads_by_net = {}
    fps = {fp.GetReference(): fp for fp in board.GetFootprints()}
    for fp in fps.values():
        for p in fp.Pads():
            if p.GetNetCode() > 0 and p.IsOnCopperLayer():
                pads_by_net.setdefault(p.GetNetname(), []).append(p)
    plane = {roles["GND"]: pcbnew.In1_Cu, roles["V3V3"]: pcbnew.In2_Cu}
    fixed = []
    for ref, num, n in (("U6", "57", 3), ("U5", "17", 1)):
        c = fps[ref].FindPadByNumber(num).GetPosition()
        cx, cy = _mm(c.x), _mm(c.y)
        offs = [0.0] if n == 1 else [-1.0, 0.0, 1.0]
        fixed.append((roles["GND"], [("via", cx + a, cy + b) for a in offs for b in offs], ["%s.%s" % (ref, num)]))
    usb = usb_pair(fps, roles)
    fixed += usb
    hand = {name for name, _, _ in usb} - set(plane) - {roles["VBUS"]}

    def hpwl(name):
        xs = [_mm(p.GetPosition().x) for p in pads_by_net[name]]
        ys = [_mm(p.GetPosition().y) for p in pads_by_net[name]]
        return (max(xs) - min(xs)) + (max(ys) - min(ys))

    names = [n for n, ps in pads_by_net.items() if len(ps) >= 2 and n not in plane and n not in hand]
    power = {roles[r] for r in ("VBAT", "VIN", "V5", "SW", "VBUS", "VLDO", "DRV_P", "DRV_N", "AMP_P", "AMP_N",
                                "V1V1")}
    # The QSPI flash nets go first: they fan out from U6's top-left corner between the two VREG_VOUT pins (45, 50),
    # and once the core-supply trace has claimed that corner QSPI_SD3 has no way out (they rip each other up until
    # one gives up).  Inside each group, shortest span first.
    flash = {n for n in names if any(p.GetParentFootprint().GetReference() == "U7" for p in pads_by_net[n])}
    order = sorted(names, key=lambda n: (n not in flash, hpwl(n)))
    # the cramped clusters (USB receptacle, crystal, QSPI flash) go before the plane fan-out vias
    early_refs = {"J6", "U8", "R46", "R47", "Y1", "R40", "U7"}
    early = {n for n in names if any(p.GetParentFootprint().GetReference() in early_refs for p in pads_by_net[n])}
    early.add(roles["V1V1"])          # U6 core supply: runs inside the QFN pad ring, claim it first
    return route(board, order, plane, power_nets=power, fixed=fixed, early=early, log=log)
