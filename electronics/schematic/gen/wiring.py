"""How a sheet connects placed pins to nets: stubs, labels, power symbols, side-collected rails and
grounds (CRAFT-171). Mixed into sheet.Sheet."""

from __future__ import annotations

from . import config
from .grid import DIR, PIN_DIRECTION, snap, snap_up


class Wiring:
    """Sheet methods that wire placed symbols to nets."""

    def connect(self, pl, key, net, stub=2.54, vertical=False):
        """Connect one pin to a net through a stub wire leaving the body. net None: no-connect flag."""
        RAILS = config.rails()
        p = pl.pin(key)
        x, y = pl.pos(p)
        dx, dy = pl.out(p)
        done = pl.__dict__.setdefault("done", set())
        if (x, y) in done:        # stacked pins (one land, two numbers) connect once
            return
        done.add((x, y))
        if net in RAILS:
            self.project.rails_used.add(net)
            if p.etype == "power_out":
                self.project.driven.add(net)
        if net is None:
            self.nc(x, y)
            return
        if dx and net in RAILS and pl.unit is not None and len(pl.sym.pins) > 2:
            # a rail on a side pin of an IC: its symbol upright at the stub end (GND down, a rail up).
            # The symbol and its value take the two rows on that side, so it moves out past what
            # those rows hold: a label's text, or the wire and arrow of a rail drawn there.
            rows = {round(pl.pos(q)[1], 3): q for q in pl.sym.unit_pins(pl.unit) if pl.out(q) == (dx, dy)}
            sgn = 1 if net == "GND" else -1
            netmap = getattr(pl, "netmap", {})
            ends = pl.__dict__.setdefault("side_ends", {})
            if net != "GND" and any(netmap.get(getattr(rows.get(round(y + k * 2.54, 3)), "number", None))
                                    not in (None, "GND") and
                                    netmap.get(getattr(rows.get(round(y + k * 2.54, 3)), "number", None)) in RAILS
                                    for k in (-1, 1)):
                # a column of rails (a PMIC's LDO outputs): each symbol turned outward, its value
                # on its own row, as a label would be
                ex = x + dx * stub
                self.wire((x, y), (ex, y))
                self.attach(net, ex, y, "right" if dx > 0 else "left")
                ends[(dx, round(y, 3))] = stub + 2.54 + len(net) * 1.16
                reach = pl.__dict__.setdefault("reach", {})
                reach[dx] = max(reach.get(dx, 0.0), ends[(dx, round(y, 3))])
                return
            if net == "GND" and self._side_ground(pl, x, y, dx, rows, netmap, ends):
                return
            half = 1.27 if net == "GND" else len(net) * 0.58
            need = 0.0
            for k in (1, 2):
                yk = round(y + sgn * 2.54 * k, 3)
                if (dx, yk) in ends:
                    reach = ends[(dx, yk)]
                else:
                    nb = rows.get(yk)
                    if nb is None:
                        continue
                    other = netmap.get(nb.number)
                    if other is None:         # a no-connect flag at the pin end, the pin number inside
                        reach = 0.75
                    elif not other:
                        continue
                    else:
                        # a rail below a ground may be drawn turned outward with its value (a
                        # column of rails): reserve the room of its text, as for a label
                        reach = (2.54 + 0.75 if other in RAILS and net != "GND"
                                 else 2.54 + len(other) * 1.16 + 1.27)
                need = max(need, reach + 1.27 + (half if k == 2 or net == "GND" else 0.0), reach + 1.27)
                if k == 1 and net != "GND":
                    need = max(need, reach + 1.27 + half)
            if net != "GND":
                # the value is centred on the symbol: it never reaches back over the body's edge or
                # the fields above it, even on the side's top row
                need = max(need, half + 1.27)
            if need:
                stub = snap(max(stub, need + (half if net == "GND" else 0.0)))
                stub = stub if abs(stub / 1.27 - round(stub / 1.27)) < 1e-6 else snap(stub + 1.27)
            ends[(dx, round(y, 3))] = stub + 0.75
            # what the symbol's value takes beyond the pin end, for the part's bbox
            reach = pl.__dict__.setdefault("reach", {})
            reach[dx] = max(reach.get(dx, 0.0), stub + half + 0.5)
            ex = x + dx * stub
            self.wire((x, y), (ex, y))
            self.project.rails_used.add(net)
            self.power(net, ex, y)
            return
        if net == "GND" and (dx, dy) != (0, 1) and stub < 5.08:
            stub = 5.08
        ex, ey = x + dx * stub, y + dy * stub
        self.wire((x, y), (ex, ey))
        self.attach(net, ex, ey, DIR[(dx, dy)], PIN_DIRECTION.get(p.etype, "pas"), vertical=vertical)

    def _side_ground(self, pl, x, y, dx, rows, netmap, ends):
        """A ground on an IC's side pin whose next row holds a neighbour (a label, a rail or a
        no-connect): a stub out past the neighbours' text, then a wire down to the first free row,
        where the GND symbol points down (CRAFT-85) below its pin instead of hanging among the
        neighbours' labels. Returns False when the next row is free (the symbol hangs at the stub
        end) or the drop would run past the side's pins (the caller's layout is kept)."""
        def taken(k):
            yk = round(y + 2.54 * k, 3)
            if (dx, yk) in ends:
                return ends[(dx, yk)]
            nb = rows.get(yk)
            if nb is None:
                return None
            other = netmap.get(nb.number)
            if other is None:             # a no-connect flag at the pin end, the pin number inside
                return 0.75
            if not other:                 # wired by hand: its stub
                return 2.54 + 1.27
            if other == "GND":            # a ground below joins this drop on a stub
                return 0.0
            return 2.54 + len(other) * 1.16 + 1.27     # a label, or a rail turned outward with its value
        drops = pl.__dict__.setdefault("gnd_drops", {}).setdefault(dx, [])
        for dist, y0, y1 in drops:        # a ground above already drops past this row: join it
            if y0 < y < y1:
                self.wire((x, y), (x + dx * dist, y))
                self.junction(x + dx * dist, y)
                ends[(dx, round(y, 3))] = dist + 0.75
                return True
        if taken(1) is None:
            return False
        k = 2
        while taken(k) is not None:
            k += 1
        if k > max((round((r - y) / 2.54) for r in rows), default=0):
            return False                  # no free row between the side's pins
        # the drop passes rows 1..k-1; the symbol takes row k+1 and its value reaches row k+2
        far = max(t for t in (taken(j) for j in range(1, k + 3)) if t is not None)
        stub = snap_up(far + 1.27 + 1.75)
        ex, yg = x + dx * stub, y + 2.54 * k
        self.wire((x, y), (ex, y), (ex, yg))
        self.project.rails_used.add("GND")
        self.power("GND", ex, yg)
        ends[(dx, round(y, 3))] = stub + 0.75
        drops.append((stub, y, yg))
        reach = pl.__dict__.setdefault("reach", {})
        reach[dx] = max(reach.get(dx, 0.0), stub + 1.75 + 0.5)
        return True

    def connect_all(self, pl, mapping, stub=2.54, collect=True):
        """Connect every pin of the unit: mapping pin key -> net (None: no-connect). Runs of
        neighbouring pins on the same edge with the same rail share one collector and one symbol."""
        pl.netmap = {pl.pin(k).number: v for k, v in mapping.items()}
        pins = []
        for key, net in mapping.items():
            if net == "":                 # wired by hand by the caller
                continue
            p = pl.pin(key)
            pins.append((p, net))
        if collect:
            done = self._collect_rails(pl, pins, stub)
        else:
            done = set()
        crowded = sum(1 for p, _ in pins if pl.out(p) == (0, -1)) > 1
        # side pins top to bottom: a rail's symbol moves out past what the rows above it hold
        pins.sort(key=lambda t: (pl.out(t[0]), pl.pos(t[0])[1]) if pl.out(t[0])[0] else ((9, 9), 0))
        for p, net in pins:
            if id(p) not in done:
                self.connect(pl, p.number, net, stub, vertical=crowded and pl.out(p) == (0, -1))

    def _collect_rails(self, pl, pins, stub):
        RAILS = config.rails()
        done = set()
        by_edge = {}
        for p, net in pins:                     # top and bottom edges: runs of any net share a collector
            if net is not None:
                d = pl.out(p)
                if d in ((0, -1), (0, 1)):
                    by_edge.setdefault(d, []).append((p, net))
        for p, net in pins:
            if net in RAILS:
                self.project.rails_used.add(net)
                if p.etype == "power_out":
                    self.project.driven.add(net)
        for p, net in pins:                     # side edges: runs of a rail join on a vertical collector
            if net in RAILS and pl.out(p) in ((-1, 0), (1, 0)):
                by_edge.setdefault(pl.out(p), []).append((p, net))
        for d, lst in by_edge.items():
            if d[0]:
                done |= self._collect_side(pl, d, lst, stub)
                continue
            lst.sort(key=lambda t: pl.pos(t[0])[0])
            # runs: consecutive pins with the same net, 2.54 mm apart or across one empty grid slot
            # (an even pin count leaves the centre of its edge empty)
            runs, cur = [], [lst[0]]
            for a in lst[1:]:
                if a[1] == cur[-1][1] and pl.pos(a[0])[0] - pl.pos(cur[-1][0])[0] < 5.08 + 1e-3:
                    cur.append(a)
                else:
                    runs.append(cur)
                    cur = [a]
            runs.append(cur)
            for run in runs:
                if len(run) < 2:
                    continue
                net = run[0][1]
                xs = [pl.pos(p)[0] for p, _ in run]
                y0 = pl.pos(run[0][0])[1]
                yc = y0 + d[1] * stub
                for p, _ in run:
                    px, py = pl.pos(p)
                    self.wire((px, py), (px, yc))
                    done.add(id(p))
                self.wire((xs[0], yc), (xs[-1], yc))
                for x in xs[1:-1]:
                    self.junction(x, yc)
                # one symbol per run, taken off the run's first end (a T, never a four-way)
                ext = (xs[0], yc + d[1] * 2.54)
                self.wire((xs[0], yc), ext)
                self.junction(xs[0], yc)
                self.attach(net, ext[0], ext[1], DIR[d], vertical=d == (0, -1))
        return done

    def _collect_side(self, pl, d, lst, stub):
        """Neighbouring pins on a side edge with the same rail: stubs to one vertical collector,
        one symbol at its end (GND below the run, a rail above it)."""
        done = set()
        lst.sort(key=lambda t: pl.pos(t[0])[1])
        runs, cur = [], [lst[0]]
        for a in lst[1:]:
            if a[1] == cur[-1][1] and abs(pl.pos(a[0])[1] - pl.pos(cur[-1][0])[1] - 2.54) < 1e-3:
                cur.append(a)
            else:
                runs.append(cur)
                cur = [a]
        runs.append(cur)
        side_ys = {round(pl.pos(p)[1], 3) for p in pl.sym.unit_pins(pl.unit) if pl.out(p) == d}
        for run in runs:
            if len(run) < 2:
                continue
            net = run[0][1]
            # a rail's value is centred on the collector: far enough out to clear the body's edge
            reach = stub if net == "GND" else max(stub, snap_up(len(net) * 0.58 + 1.27))
            xc = pl.pos(run[0][0])[0] + d[0] * reach
            ys = [pl.pos(p)[1] for p, _ in run]
            beyond = ys[-1] + 2.54 if net == "GND" else ys[0] - 2.54
            if round(beyond, 3) in side_ys:     # the symbol would sit on a neighbour's row: one per pin
                continue
            # its value text takes the next row too: past that neighbour's label when it is taken
            sgn = 1 if net == "GND" else -1
            two = (ys[-1] if net == "GND" else ys[0]) + sgn * 5.08
            nb = {round(pl.pos(p)[1], 3): p for p in pl.sym.unit_pins(pl.unit) if pl.out(p) == d}.get(round(two, 3))
            other = None if nb is None else getattr(pl, "netmap", {}).get(nb.number)
            if (other or (nb is not None and other is None)) and net != "GND":
                # its value text would reach that neighbour's label or pin number (a no-connect
                # pin): the symbol turns outward on a stub off the run's first row instead
                for p, _ in run:
                    px, py = pl.pos(p)
                    self.wire((px, py), (xc, py))
                    done.add(id(p))
                self.wire((xc, ys[0]), (xc, ys[-1]))
                for y in ys[1:-1]:
                    self.junction(xc, y)
                self.junction(xc, ys[0])
                self.wire((xc, ys[0]), (xc + d[0] * 2.54, ys[0]))
                self.attach(net, xc + d[0] * 2.54, ys[0], "left" if d[0] < 0 else "right")
                # the turned symbol's value reads outward from the stub end: the part's bbox holds it
                far = pl.__dict__.setdefault("reach", {})
                far[d[0]] = max(far.get(d[0], 0.0), reach + 2.54 + len(net) * 1.16 + 1.27)
                continue
            for p, _ in run:
                px, py = pl.pos(p)
                self.wire((px, py), (xc, py))
                done.add(id(p))
            for y in ys[1:-1]:
                self.junction(xc, y)
            if net == "GND" and nb is not None and other != "GND":
                # a pin two rows below: the ground symbol and its text further out, clear of that
                # pin's no-connect flag and number, or past its label's text
                out = 2.54 if other is None else snap_up(2.54 + len(other) * 1.16 + 2.54)
                xg = xc + d[0] * out
                self.wire((xc, ys[0]), (xc, ys[-1]), (xg, ys[-1]), (xg, ys[-1] + 2.54))
                self.junction(xc, ys[-1])
                self.attach(net, xg, ys[-1] + 2.54, "down")
            elif net == "GND":
                self.wire((xc, ys[0]), (xc, ys[-1] + 2.54))
                self.junction(xc, ys[-1])
                self.attach(net, xc, ys[-1] + 2.54, "down")
            else:
                self.wire((xc, ys[0] - 2.54), (xc, ys[-1]))
                self.junction(xc, ys[0])
                self.attach(net, xc, ys[0] - 2.54, "up")
        return done

    def flag_mid(self, pl, key, direction):
        """A PWR_FLAG on a branch from the middle of a pin's stub: for a rail driven through a
        passive part (inductor, measurement link) or from a block not drawn yet (ERC)."""
        p = pl.pin(key)
        x, y = pl.pos(p)
        dx, dy = pl.out(p)
        mx, my = x + dx * 1.27, y + dy * 1.27
        ox, oy = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}[direction]
        ex, ey = mx + ox * 5.08, my + oy * 5.08
        self.junction(mx, my)
        self.wire((mx, my), (ex, ey))
        self.power(None, ex, ey, angle={"up": 0, "left": 90, "down": 180, "right": 270}[direction], flag=True)

    def flag_net(self, net, x=None, y=None, since=None, side=None):
        """A PWR_FLAG for a net fed through a passive part (inductor, link, filter resistor) or from a
        block not drawn yet, always on a branch of the net's own wire outside the groups' text
        (CRAFT-85): at (x, y), a point inside one of its wires; or, for a part drawn inside a group
        that moves later, on the stub of the net's label that leaves the feeding part: the first
        label of the net drawn after the mark `since` (Sheet.mark()[1]) whose direction is `side`
        (draw.local_flags places it once the groups are laid out). KiCad 10.0.7's ERC reports a
        flag on an island of power symbols as pin_not_connected, so a flag cannot sit on the power
        overview; and a local net cannot reach another sheet."""
        if x is not None:
            self.flag_at(x, y, "down", 2.54)
        elif since is not None and side:
            self.project.flag_points.append((self, net, since, side))
        else:
            raise SystemExit(f"generator: {self.name}: a PWR_FLAG for {net} needs a wire to hang from")

    def flag_at(self, x, y, direction, length=5.08):
        """A PWR_FLAG on a branch from (x, y), a point inside an existing wire. The flag hangs
        below the branch end, so its text reads horizontally."""
        ox, oy = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}[direction]
        ex, ey = x + ox * length, y + oy * length
        self.junction(x, y)
        self.wire((x, y), (ex, ey))
        self.power(None, ex, ey, angle=180, flag=True)
