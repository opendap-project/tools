"""Schematic sheet writer: sheets, placed symbols, nets resolved into labels.

Blocks connect pins to nets by name. A net used on one sheet only gets local labels; a net used on
several sheets crosses the hierarchy through hierarchical labels and sheet pins, which are worked
out here from where each net is used. Rails connect through power symbols named as the power tree.
"""

from __future__ import annotations

import posixpath
import uuid

from . import config, library
from .grid import DIR, G, LABEL_ANGLE, PIN_DIRECTION, snap, snap_down, snap_up  # noqa: F401 (re-exported)
from .library import outward, rotate
from .sx import n, q
from .wiring import Wiring

PAPER = {"A4": (297.0, 210.0), "A3": (420.0, 297.0)}


def uid(*parts):
    """An item's uuid: derived from the project's namespace and the item's parts, so a run is repeatable."""
    return str(uuid.uuid5(config.get().namespace, "/".join(map(str, parts))))


def eff(size=1.27, hide=False, justify=None, bold=False):
    font = f"(font (size {n(size)} {n(size)}){' (bold yes)' if bold else ''})"
    j = f" (justify {justify})" if justify else ""
    return f"(effects {font}{j})" + (" (hide yes)" if hide else "")


class NetPoint:
    """A place where a net leaves a wire end: rendered later as a label or hierarchical label."""

    def __init__(self, sheet, net, x, y, direction, ptype):
        self.sheet, self.net, self.x, self.y = sheet, net, x, y
        self.direction, self.ptype = direction, ptype


class Placed:
    def __init__(self, sheet, sym, ref, unit, x, y, angle):
        self.sheet, self.sym, self.ref, self.unit = sheet, sym, ref, unit
        self.x, self.y, self.angle = x, y, angle

    def pin(self, key):
        """A pin of this unit by number, or by name when unique."""
        try:
            return self.sym.pin(key, self.unit)
        except KeyError:
            ps = self.sym.pins_named(key, self.unit)
            if len(ps) != 1:
                raise KeyError(f"{self.ref}: pin {key!r} not found or ambiguous ({len(ps)})")
            return ps[0]

    def pos(self, p):
        dx, dy = rotate(p.x, -p.y, self.angle)
        return round(self.x + dx, 4), round(self.y + dy, 4)

    def out(self, p):
        return outward(p, self.angle)


class Sheet(Wiring):
    def __init__(self, project, name, role, title, purpose, paper="A4", block=None):
        self.project, self.name, self.role = project, name, role
        # the file's name keys every uuid of the sheet, not its folder: a block moved into a folder of its own
        # keeps its uuids (its name is relative to the project folder, with / between folders)
        self.key = posixpath.basename(name)
        self.title, self.purpose, self.paper = title, purpose, paper
        self.block = block or (role if role.startswith("blk.") else None)
        project_name = config.get().project
        self.uuid = uid(project_name, "sheet-file", self.key)
        self.sheet_uuid = uid(project_name, "sheet-symbol", self.key)
        self.items, self.lib = [], {}
        self.points = []           # NetPoints
        self.children = []         # ChildSheet
        self.parent = None
        self.page = None
        self.placed = []           # Placed symbols (for the BOM / checks)
        self.counters = {}
        self.base = None
        self.inst_path = None
        self.junctions = set()
        self.rails_here = set()    # rails with a power symbol on this sheet (zone net classes)

    # ------------------------------------------------------------------ basics
    def use(self, sym):
        self.lib[sym.lib_id] = sym.text

    def add(self, s):
        self.items.append(s)

    def wire(self, *pts):
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            if (x1, y1) == (x2, y2):
                continue
            self.add(f"(wire (pts (xy {n(x1)} {n(y1)}) (xy {n(x2)} {n(y2)})) (stroke (width 0) (type default)) "
                     f"(uuid {q(uid(self.key, 'w', x1, y1, x2, y2))}))")

    def bus(self, *pts):
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            if (x1, y1) == (x2, y2):
                continue
            self.add(f"(bus (pts (xy {n(x1)} {n(y1)}) (xy {n(x2)} {n(y2)})) (stroke (width 0) (type default)) "
                     f"(uuid {q(uid(self.key, 'b', x1, y1, x2, y2))}))")

    def junction(self, x, y):
        key = (round(x, 3), round(y, 3))
        if key in self.junctions:
            return
        self.junctions.add(key)
        self.add(f"(junction (at {n(x)} {n(y)}) (diameter 0) (color 0 0 0 0) (uuid {q(uid(self.key, 'j', *key))}))")

    def nc(self, x, y):
        self.add(f"(no_connect (at {n(x)} {n(y)}) (uuid {q(uid(self.key, 'nc', x, y))}))")

    def text(self, s, x, y, size=1.27, bold=False):
        self.add(f"(text {q(s)} (exclude_from_sim no) (at {n(x)} {n(y)} 0) {eff(size, justify='left bottom', bold=bold)} "
                 f"(uuid {q(uid(self.key, 't', s[:60], x, y))}))")

    def text_box(self, s, x, y, w, h=None):
        if h is None:
            h = G * -(-(len(s.split("\n")) * 2.2 + 3.81) // G)
        self.add(f"(text_box {q(s)} (exclude_from_sim no) (at {n(x)} {n(y)} 0) (size {n(w)} {n(h)}) "
                 "(margins 1.905 1.905 1.905 1.905) (stroke (width 0) (type default)) (fill (type none)) "
                 f"{eff(justify='left top')} (uuid {q(uid(self.key, 'tb', s[:60]))}))")
        return h

    def group_box(self, title, x, y, w, h):
        self.add(f"(rectangle (start {n(x)} {n(y)}) (end {n(x + w)} {n(y + h)}) (stroke (width 0) (type dash)) "
                 f"(fill (type none)) (uuid {q(uid(self.key, 'r', title, x, y))}))")
        self.text(title, x + G, y - G, size=2.54)

    def table(self, x, y, widths, rows, key, title=None):
        """A KiCad table (CRAFT-176); the first row is the header. Each row is as tall as its
        longest wrapped cell (text_lines). Returns its height."""
        if title:
            self.text(title, x, y - G, size=2.54)
        heights = [row_height(row, widths) for row in rows]
        cells = []
        cy = y
        for r, row in enumerate(rows):
            cx = x
            for ci, cell in enumerate(row):
                w = widths[ci]
                cells.append(f"(table_cell {q(cell)} (exclude_from_sim no) (at {n(cx)} {n(cy)} 0) (size {n(w)} {n(heights[r])}) "
                             f"(margins 0.9525 0.9525 0.9525 0.9525) (span 1 1) (fill (type none)) "
                             f"{eff(justify='left top', bold=(r == 0))} (uuid {q(uid(self.key, key, r, ci))}))")
                cx += w
            cy += heights[r]
        self.add(f"(table (column_count {len(widths)}) (border (external yes) (header yes) (stroke (width 0) (type solid))) "
                 f"(separators (rows yes) (cols yes) (stroke (width 0) (type solid))) "
                 f"(column_widths {' '.join(n(w) for w in widths)}) (row_heights {' '.join(n(h) for h in heights)}) "
                 f"(cells {' '.join(cells)}))")
        return sum(heights)

    def mark(self):
        return len(self.items), len(self.points)

    def shift(self, mark, dx, dy):
        """Move everything drawn since `mark` by (dx, dy): lays a hand-wired circuit out on the page."""
        import re as _re
        i0, p0 = mark

        def mv(m):
            return f"({m.group(1)} {n(float(m.group(2)) + dx)} {n(float(m.group(3)) + dy)}"
        pat = _re.compile(r"\((at|xy|start|end) (-?[\d.]+) (-?[\d.]+)")
        for i in range(i0, len(self.items)):
            it = self.items[i]
            if it.startswith(("(symbol", "(wire", "(bus ", "(junction", "(no_connect", "(rectangle", "(text ")):
                self.items[i] = pat.sub(mv, it)
        for p in self.points[p0:]:
            p.x, p.y = round(p.x + dx, 4), round(p.y + dy, 4)
        jre = _re.compile(r"\(junction \(at (-?[\d.]+) (-?[\d.]+)\)")
        self.junctions = set()
        for it in self.items:
            m = jre.match(it)
            if m:
                self.junctions.add((round(float(m.group(1)), 3), round(float(m.group(2)), 3)))

    # ------------------------------------------------------------------ references
    def next_ref(self, prefix):
        c = self.counters.get(prefix, 0) + 1
        self.counters[prefix] = c
        return f"{prefix}{self.base + c}"

    # ------------------------------------------------------------------ symbols
    def place(self, sym, ref, x, y, unit=1, angle=0, fields=None, shown=None, ref_at=None, val_at=None,
              in_bom=True, on_board=True, dnp=False, variants=None, value=None):
        """Place one unit of a symbol. fields: hidden fields; shown: extra shown fields (Spec)."""
        self.use(sym)
        x, y = snap(x), snap(y)
        pl = Placed(self, sym, ref, unit, x, y, angle)
        f = {k: v for k, v in sym.props.items() if not k.startswith("ki_") and k not in ("Reference", "Value")}
        if sym.name in library.SECOND_SOURCES and library.LIBS[sym.nick][1] == "opendap":
            f["Second_Source"] = library.SECOND_SOURCES[sym.name]   # the BOM's choice (hardware/bom/)
            if "Second_Source" not in (fields or {}):
                library.SECOND_SOURCES_USED.add(sym.name)
        f.update(fields or {})
        val_text = value if value is not None else sym.props.get("Value", sym.name)
        on_place = config.get().on_place
        if on_place is not None and not ref.startswith("#"):
            f = on_place(self.block, ref, f, val_text)      # the board's own swaps and project-library lands
        self.project.parts.append((self, pl, f, val_text, in_bom, dnp, variants or {}))
        x0, y0, x1, y1 = sym.body(unit)
        # fields (rotation 0, unless given): on a side of the body with no pins, value above the
        # reference so that a unit name after the reference never meets it
        if ref_at is None and angle in (0, 180):
            side = field_side(sym, unit)
            ref_label = ref + (sym.unit_names.get(unit, "") if len(sym.units) > 1 else "")
            if side == "top":
                tops = [p.x for p in sym.unit_pins(unit) if p.side() == "top"]
                fx = x + (max(tops) + G if tops else x0)      # right of the top pins, clear of their wires
                ref_at, val_at = (fx, y - y1 - 2 * G), val_at or (fx, y - y1 - 4 * G)
            elif side == "bottom":
                ref_at, val_at = (x + x0, y - y0 + 4 * G), val_at or (x + x0, y - y0 + 2 * G)
            elif side == "left":
                wmax = max(len(ref_label), len(value or sym.name)) * 1.16
                ref_at, val_at = (x + x0 - 1.27 - wmax, y - y1 + 2 * G), val_at or (x + x0 - 1.27 - wmax, y - y1)
            else:
                ref_at, val_at = (x + x1 + 1.27, y - y1 + 2 * G), val_at or (x + x1 + 1.27, y - y1)
        elif ref_at is None:
            ref_at = (x + 2.54, y - G)
        if val_at is None:
            val_at = (ref_at[0], ref_at[1] + 2 * G) if angle not in (0, 180) else (ref_at[0], ref_at[1] - 2 * G)
        is_power = ref.startswith("#")
        fa = angle if angle in (90, 270) else 0
        props = [("Reference", ref, ref_at, is_power), ("Value", val_text, val_at, False)]
        sx, sy = val_at[0], val_at[1] + 2 * G if angle in (90, 270) else val_at[1] + 2 * G
        for k, v in (shown or {}).items():
            props.append((k, v, (sx, sy), False))
            sy += 2 * G
        # the shown fields' text extents (horizontal, left-justified), for the callers' bboxes
        pl.texts = [(px, py, px + len(str(v)) * 1.16, py) for k, v, (px, py), hide in props
                    if not hide and fa == 0]
        body = [f"(symbol (lib_id {q(sym.lib_id)}) (at {n(x)} {n(y)} {angle}) (unit {unit}) (body_style 1) "
                f"(exclude_from_sim no) (in_bom {'yes' if in_bom else 'no'}) (on_board {'yes' if on_board else 'no'}) "
                f"(dnp {'yes' if dnp else 'no'}) (uuid {q(uid(self.key, 's', ref, unit))})"]
        for k, v, (px, py), hide in props:
            body.append(f"  (property {q(k)} {q(v)} (at {n(px)} {n(py)} {fa}) "
                        f"{eff(hide=hide, justify=None if fa else 'left')})")
        for k, v in f.items():
            body.append(f"  (property {q(k)} {q(v)} (at {n(x)} {n(y)} 0) {eff(hide=True)})")
        for p in sym.unit_pins(unit):
            body.append(f"  (pin {q(p.number)} (uuid {q(uid(self.key, 'p', ref, unit, p.number))}))")
        body.append("  (instances (project {} (path @PATH@ (reference {}) (unit {}){})))".format(
            q(config.get().project), q(ref), unit, "".join(_variant(name, v) for name, v in (variants or {}).items())))
        body.append(")")
        self.add("\n".join(body))
        self.placed.append(pl)
        return pl

    def power(self, rail, x, y, angle=0, flag=False, vertical=False):
        """A power symbol whose pin is at (x, y): GND points down, rails point away (angle)."""
        if flag:
            sym = library.load("power", "PWR_FLAG")
            ref = self.project.next_power("#FLG")
            value = "PWR_FLAG"
        else:
            sym = library.load("power", "GND" if rail == "GND" else "VCC")
            ref = self.project.next_power("#PWR")
            value = rail
            self.rails_here.add(rail)
            if rail == "GND":
                angle = 0
        self.use(sym)
        up = rail != "GND" and not flag
        vx, vy = x, y - 3.81 if up else (y + 5.08 if flag and angle == 180 else y + 3.81)
        if up and angle == 180:            # a rail pointing down: its value below the symbol
            vy = y + 4.445
        if angle in (90, 270):
            vx, vy = (x - 2.54 if angle == 90 else x + 2.54), y
        fa = angle if angle in (90, 270) else 0
        just = "right" if angle == 90 else ("left" if angle == 270 else None)
        self.add("\n".join([
            f"(symbol (lib_id {q(sym.lib_id)}) (at {n(x)} {n(y)} {angle}) (unit 1) (body_style 1) (exclude_from_sim no) "
            f"(in_bom yes) (on_board yes) (dnp no) (uuid {q(uid(self.key, 'pw', ref))})",
            f"  (property \"Reference\" {q(ref)} (at {n(x)} {n(y)} {fa}) {eff(hide=True)})",
            (f"  (property \"Value\" {q(value)} (at {n(x)} {n(y - 3.81)} 90) {eff(justify='left')})" if vertical and angle == 0 and up else
             f"  (property \"Value\" {q(value)} (at {n(vx)} {n(vy)} {(360 - angle) % 360 if angle in (90, 270) else 0}) {eff(justify=just)})"),
            f"  (property \"Footprint\" \"\" (at {n(x)} {n(y)} 0) {eff(hide=True)})",
            f"  (property \"Datasheet\" \"\" (at {n(x)} {n(y)} 0) {eff(hide=True)})",
            f"  (pin \"1\" (uuid {q(uid(self.key, 'pwp', ref))}))",
            f"  (instances (project {q(config.get().project)} (path @PATH@ (reference {q(ref)}) (unit 1))))",
            ")"]))

    # ------------------------------------------------------------------ connections
    def point(self, net, x, y, direction, ptype="pas"):
        """A net leaves at (x, y) going `direction` (left/right/up/down): label decided later."""
        self.points.append(NetPoint(self, net, x, y, direction, ptype))

    def attach(self, net, x, y, direction, ptype="pas", vertical=False):
        """Connect (x, y), a wire end facing `direction`, to `net`: power symbol, no-connect or label."""
        if net is None:
            self.nc(x, y)
        elif net in config.rails():
            self.project.rails_used.add(net)
            if net == "GND":
                self.power("GND", x, y)
            else:
                self.power(net, x, y, angle={"up": 0, "left": 90, "down": 180, "right": 270}[direction],
                           vertical=vertical)
        else:
            self.point(net, x, y, direction, ptype)

    def two_pin(self, sym, ref, x, y, net1, net2, angle=0, fields=None, shown=None, stub=2.54, **kw):
        """A two-pin part with each pin taken to a net through a short stub."""
        pl = self.place(sym, ref, x, y, angle=angle, fields=fields, shown=shown, **kw)
        for key, net in (("1", net1), ("2", net2)):
            self.connect(pl, key, net, stub)
        return pl

    # ------------------------------------------------------------------ hierarchy
    def sheetfile(self):
        """This sheet's file as its parent's sheet symbol names it: relative to the parent's folder, as KiCad
        resolves a Sheetfile."""
        return posixpath.relpath(self.name, posixpath.dirname(self.parent.name) or ".")

    def child(self, sheet, x, y, w=None, sides=None):
        sheet.parent = self
        cs = ChildSheet(sheet, x, y, w, sides or {})
        self.children.append(cs)
        return cs


class ChildSheet:
    def __init__(self, sheet, x, y, w, sides):
        self.sheet, self.x, self.y, self.w, self.sides = sheet, x, y, w, sides
        self.pins = []   # (net, shape, side, offset), filled by the resolver
        self.h = None


TABLE_CHAR = 1.1      # mm per character of 1.27 mm table text (mixed case, with margin)
LINE = 2.032          # mm between wrapped lines of 1.27 mm text


def text_lines(s, width):
    """Lines a cell's text takes when KiCad wraps it at word boundaries in `width` mm."""
    cpl = max(1, int((width - 1.905) / TABLE_CHAR))
    lines, cur = 1, 0
    for word in str(s).split():
        k = len(word)
        if cur and cur + 1 + k > cpl:
            lines, cur = lines + 1, k
        else:
            cur = cur + 1 + k if cur else k
    return lines


def row_height(row, widths):
    lines = max(text_lines(c, w) for c, w in zip(row, widths))
    return snap(5.08 + (lines - 1) * LINE + 0.6) if lines > 1 else 5.08


def field_side(sym, unit):
    """The side of a unit's body where its reference and value go: the first of top, bottom,
    left, right with no pins (top when every side has pins)."""
    sides = {p.side() for p in sym.unit_pins(unit)}
    for s in ("top", "bottom", "left", "right"):
        if s not in sides:
            return s
    return "top"


def _variant(name, v):
    parts = [f"(variant (name {q(name)})"]
    if v.get("dnp"):
        parts.append("(dnp yes)")
    for k, val in v.get("fields", {}).items():
        parts.append(f"(field (name {q(k)}) (value {q(val)}))")
    return " " + " ".join(parts) + ")"
