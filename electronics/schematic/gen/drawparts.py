"""Drawing helpers for block sheets: IC units wired to nets, two-pin parts from the catalog, decoupling
groups, dividers, side collectors and deferred PWR_FLAGs."""

from __future__ import annotations

from . import config, library
from .grid import CHAR, snap, snap_down, snap_up


def cat():
    """The run's parts catalog (config.Config.catalog)."""
    return config.get().catalog


def label_len(net):
    return 0 if net is None or net in config.rails() else len(net) * CHAR + 2.54


def unit_extent(sym, unit, nets):
    """Space a unit needs around its body: (left, right, top, bottom) beyond the pin ends, mm:
    stub, then a label (its text) or a power symbol (its value)."""
    from .sheet import field_side
    left = right = 0.0
    top = bottom = 0.0
    n_top = sum(1 for p in sym.unit_pins(unit) if p.side() == "top")
    for p in sym.unit_pins(unit):
        net = nets.get(p.number)
        if net is None or net in ("__missing__", ""):
            continue
        s = p.side()
        text = len(net) * CHAR
        if s in ("left", "right"):
            need = 2.54 + (2.54 + text if net in config.rails() and net != "GND" else (5.08 if net == "GND" else 1.27 + text))
            if s == "left":
                left = max(left, need)
            else:
                right = max(right, need)
        elif s == "top":
            if net in config.rails() and net != "GND":
                # a run of the rail on that edge takes a collector and a 2.54 mm riser first; then
                # the symbol and its value (upright when the edge is crowded)
                run = sum(1 for q in sym.unit_pins(unit) if q.side() == "top" and nets.get(q.number) == net) > 1
                need = (5.08 if run else 2.54) + 3.81 + (text + (1.27 if run else 0.0) if n_top > 1 else 1.27)
            else:
                need = 2.54 + 1.27 + text
            top = max(top, need)
        else:
            need = 2.54 + (6.35 if net in config.rails() else 1.27 + text)
            bottom = max(bottom, need)
    side = field_side(sym, unit)      # reference and value: two lines of text on that side
    if side == "left":
        left = max(left, (len(sym.name) + 4) * CHAR + 2.54)
    elif side == "right":
        right = max(right, (len(sym.name) + 4) * CHAR + 2.54)
    elif side == "top":
        top = max(top, 7.62)
    elif side == "bottom":
        bottom = max(bottom, 7.62)
    return left, right, top, bottom


def unit_box(sym, unit):
    """Pin-end bounding box of a unit in schematic offsets from its origin: (x0, y0, x1, y1)."""
    pins = sym.unit_pins(unit)
    bx0, by0, bx1, by1 = sym.body(unit)
    xs = [p.x for p in pins] + [bx0, bx1]
    ys = [-p.y for p in pins] + [-by0, -by1]
    return min(xs), min(ys), max(xs), max(ys)


def place_unit(sheet, sym, ref, unit, x, y, nets, flds, value=None, collect=True):
    """Place a unit with its origin at (x, y) and wire every pin to its net (None: no-connect)."""
    pl = sheet.place(sym, ref, x, y, unit=unit, fields=flds, value=value)
    mapping = {p.number: nets.get(p.number, "__missing__") for p in sym.unit_pins(unit)}
    missing = [k for k, v in mapping.items() if v == "__missing__"]
    if missing:
        raise SystemExit(f"generator: {ref} unit {unit}: pins without a net: {missing[:8]}")
    sheet.connect_all(pl, mapping, collect=collect)
    return pl


def put_unit(sheet, sym, ref, unit, x_left, y_top, nets, flds, value=None):
    """Place a unit so that its labels start at x_left and its top symbols at y_top.
    Returns (x_right, y_bottom) of the space it takes, labels and symbols included."""
    bx0, by0, bx1, by1 = unit_box(sym, unit)
    left, right, top, bottom = unit_extent(sym, unit, nets)
    ox = snap(x_left + left - bx0)
    oy = snap(y_top + top - by0)
    place_unit(sheet, sym, ref, unit, ox, oy, nets, flds, value=value)
    return ox + bx1 + right, oy + by1 + bottom


def flow_units(sheet, sym, ref, units, nets, flds, x0, y0, x_max, value=None, gap=7.62):
    """Place units left to right from (x0, y0), wrapping to a new row at x_max. Returns the bottom y."""
    x, y, row_h = x0, y0, 0.0
    for u in units:
        bx0, by0, bx1, by1 = unit_box(sym, u)
        left, right, top, bottom = unit_extent(sym, u, nets)
        w = (bx1 - bx0) + left + right
        if x + w > x_max and x > x0:
            x, y, row_h = x0, y + row_h + gap, 0.0
        ox = snap(x + left - bx0)
        oy = snap(y + top - by0)
        place_unit(sheet, sym, ref, u, ox, oy, nets, flds, value=value)
        h = (by1 - by0) + top + bottom
        # each unit's footprint with its labels: a sheet below may start a group under a short unit
        sheet.unit_boxes = getattr(sheet, "unit_boxes", []) + [(x, y, x + w, y + h)]
        x += w + gap
        row_h = max(row_h, (by1 - by0) + top + bottom)
    return y + row_h


def decouple(sheet, rail, keys, x, y, block, refs_out=None, pitch=10.16):
    """A decoupling group: the rail as a power symbol on a horizontal wire, capacitors hanging from
    it in placement order (smallest first, nearest the pins), each to its own ground symbol. Each
    capacitor carries the hidden field `Decoupling` (the rail), which the placement checks.
    (x, y) is the rail symbol's pin. Returns the x after the group."""
    csym = library.load("Device", "C")
    keys = [cat().compact(k, block, rail, "GND") for k in keys]
    x, y = snap(x), snap(y)
    # wide enough for the reference, value and spec to the right of each capacitor
    longest = max(max(len(cat().parts[k]["value"]), len(cat().parts[k].get("spec") or ""), 5) for k in keys)
    # text from 2.54 mm right of the axis, 0.5 mm clear of the next capacitor's plate (2.032 mm)
    pitch = max(pitch, -(-(longest * CHAR + 5.08) // 2.54) * 2.54)
    xs = [snap(x + 5.08 + i * pitch) for i in range(len(keys))]
    sheet.attach(rail, x, y, "up")
    sheet.project.rails_used.add(rail)
    sheet.wire((x, y), (xs[-1], y))
    for i, (cx, key) in enumerate(zip(xs, keys)):
        p = cat().parts[key]
        ref = sheet.next_ref("C")
        cy = y + 6.35
        sheet.wire((cx, y), (cx, cy - 3.81))
        if i < len(xs) - 1:
            sheet.junction(cx, y)
        shown = {"Spec": p["spec"]} if p.get("spec") else None
        # Decoupling: the rail this capacitor decouples; pcb/proximity.py holds it within its bound of
        # the nearest supply pin of the rail (PCB-P-10)
        sheet.place(csym, ref, cx, cy, fields=cat().fields(key, block, Decoupling=rail), shown=shown, value=p["value"],
                    ref_at=(cx + text_dx("C"), cy - 1.27), val_at=(cx + text_dx("C"), cy + 1.27))
        sheet.wire((cx, cy + 3.81), (cx, cy + 6.35))
        sheet.power("GND", cx, cy + 6.35)
        if refs_out is not None:
            refs_out.append((ref, p["value"]))
    sheet.last_pitch = pitch
    return xs[-1] + pitch


KIND_SYMBOL = {"R": "R", "C": "C", "L": "L", "F": "Fuse", "RT": "Thermistor_NTC"}
KIND_LIB = {"RT": "opendap-generic"}            # stock Device:Thermistor_NTC carries TH (CRAFT-130)


def text_dx(kind):
    """Offset of a vertical two-pin part's text from its axis: clear of the capacitor plates
    (+-2.032 mm) and the thermistor's slanted line (1.778 mm), else 1.27 mm (CRAFT-175)."""
    return 2.54 if kind in ("C", "RT") else 1.27


def kind_symbol(kind):
    return library.load(KIND_LIB.get(kind, "Device"), KIND_SYMBOL.get(kind, "R"))


def two_pin_h(sheet, key, x, y, net_l, net_r, block, extra=None, dnp=False, variants=None, ref=None, stub=2.54,
              prefix=None, above=False):
    """A horizontal two-pin part (resistor, link, net tie) with pin 1 on the left."""
    p = cat().parts[key]
    sym = library.load("Device", "NetTie_2") if p["kind"] == "NT" else kind_symbol(p["kind"])
    ref = ref or sheet.next_ref(prefix or p["kind"])
    shown = {"Spec": p["spec"]} if p.get("spec") else None
    f = cat().fields(key, sheet.block)
    f.update(extra or {})
    if p["kind"] == "NT":
        # above: both fields over the tie, so a flag can hang below its stub
        pl = sheet.place(sym, ref, x, y, angle=0, fields=f, value=p["value"], in_bom=False,
                         ref_at=(x - 2.54, y - 6.35 if above else y - 2.54),
                         val_at=(x - 2.54, y - 3.81 if above else y + 3.81))
        for key_, net in (("1", net_l), ("2", net_r)):
            sheet.connect(pl, key_, net, stub)
        return ref
    off = 3.81 if p["kind"] == "C" else 2.54        # a capacitor's plates reach 2.03 mm above and below
    pl = sheet.place(sym, ref, x, y, angle=90, fields=f, shown=shown, value=p["value"], dnp=dnp,
                     variants=variants, ref_at=(x, y - off), val_at=(x, y + off))
    for key_, net in (("1", net_l), ("2", net_r)):
        sheet.connect(pl, key_, net, stub)
    sheet.last = pl
    return ref


def two_pin_v(sheet, key, x, y, net_top, net_bottom, block, extra=None, dnp=False, variants=None, stub=2.54):
    """A vertical two-pin part with pin 1 at the top."""
    key = cat().compact(key, sheet.block, net_top, net_bottom)
    p = cat().parts[key]
    sym = kind_symbol(p["kind"])
    ref = sheet.next_ref(p["kind"])
    shown = {"Spec": p["spec"]} if p.get("spec") else None
    f = cat().fields(key, sheet.block)
    f.update(extra or {})
    pl = sheet.place(sym, ref, x, y, fields=f, shown=shown, value=p["value"], dnp=dnp, variants=variants,
                     ref_at=(x + text_dx(p["kind"]), y - 1.27), val_at=(x + text_dx(p["kind"]), y + 1.27))
    for key_, net in (("1", net_top), ("2", net_bottom)):
        sheet.connect(pl, key_, net, stub)
    sheet.last = pl
    return ref


def vpart(sheet, key, x, y, **kw):
    """A vertical two-pin part (pin 1 at the top), not wired: returns its pin ends (top, bottom)."""
    p = cat().parts[key]
    sym = kind_symbol(p["kind"])
    ref = kw.pop("ref", None) or sheet.next_ref(p["kind"])
    f = cat().fields(key, sheet.block)
    f.update(kw.pop("extra", None) or {})
    shown = {"Spec": p["spec"]} if p.get("spec") else None
    side = kw.pop("text", "right")
    tx = x + text_dx(p["kind"]) if side == "right" else x - text_dx(p["kind"])
    if p.get("in_bom") is False:
        kw.setdefault("in_bom", False)
    pl = sheet.place(sym, ref, x, y, fields=f, shown=shown, value=p["value"],
                     ref_at=(tx, y - 1.27), val_at=(tx, y + 1.27), **kw)
    if side == "left":
        _justify_right(sheet)
    sheet.last = pl
    return pl.pos(pl.pin("1")), pl.pos(pl.pin("2"))


def hpart(sheet, key, x, y, **kw):
    """A horizontal two-pin part (pin 1 at the left), not wired: returns its pin ends (left, right)."""
    p = cat().parts[key]
    sym = kind_symbol(p["kind"])
    ref = kw.pop("ref", None) or sheet.next_ref(kw.pop("prefix", None) or p["kind"])
    f = cat().fields(key, sheet.block)
    f.update(kw.pop("extra", None) or {})
    shown = {"Spec": p["spec"]} if p.get("spec") else None
    above = kw.pop("text", "above") == "above"
    if above:   # reference, value and spec stacked above the part, clear of wires below it
        ref_at, val_at = (x, y - 7.62 if shown else y - 5.08), (x, y - 5.08 if shown else y - 2.54)
    else:
        ref_at, val_at = (x, y + 2.54), (x, y + 5.08)
    pl = sheet.place(sym, ref, x, y, angle=90, fields=f, shown=shown, value=p["value"],
                     ref_at=ref_at, val_at=val_at, **kw)
    sheet.last = pl
    return pl.pos(pl.pin("1")), pl.pos(pl.pin("2"))


def _justify_right(sheet):
    it = sheet.items[-1]
    sheet.items[-1] = it.replace("(justify left)", "(justify right)")


def gnd(sheet, x, y):
    sheet.power("GND", x, y)


def _on_wire(sheet, x, y):
    """(x, y) lies on one of the sheet's wires."""
    import re
    for it in sheet.items:
        m = re.match(r"\(wire \(pts \(xy (\S+) (\S+)\) \(xy (\S+) (\S+)\)\)", it)
        if m:
            x0, y0, x1, y1 = map(float, m.groups())
            if min(x0, x1) - 1e-3 <= x <= max(x0, x1) + 1e-3 and min(y0, y1) - 1e-3 <= y <= max(y0, y1) + 1e-3 \
                    and (abs(x0 - x1) < 1e-3 or abs(y0 - y1) < 1e-3):
                return True
    return False


def local_flags(sheet):
    """PWR_FLAGs deferred by Sheet.flag_net(since=, side=): each on a branch from the middle of the
    stub that leaves the feeding part towards the net's label, once the groups are in place. A
    horizontal stub takes the flag below it; a vertical one, on a branch to the right (the label's
    text reads on the left of a vertical wire)."""
    for s, net, since, side in sheet.project.flag_points:
        if s is not sheet:
            continue
        p = next((p for p in sheet.points[since:] if p.net == net and p.direction == side), None)
        if p is None:
            raise SystemExit(f"generator: {sheet.name}: no {side} label of {net} to hang its PWR_FLAG from")
        dx, dy = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}[side]
        mx, my = p.x - dx * 1.27, p.y - dy * 1.27
        if not _on_wire(sheet, mx, my):      # the label sits on the pin end itself: branch there
            mx, my = p.x, p.y
        if dy:
            sheet.flag_at(mx, my, "right", 5.08)
        else:
            sheet.flag_at(mx, my, "down", 2.54)


def ic(sheet, lib, name, x, y, pins, extra=None, value=None, stub=2.54, collect=True, prefix="U"):
    """Place a one-unit IC and wire every pin: `pins` maps pin numbers or (unique) names to nets
    (None: no-connect flag). Every pin must be listed. Returns the placed symbol."""
    sym = library.load(lib, name)
    ref = sheet.next_ref(prefix)
    f = {"Block": sheet.block}
    f.update(extra or {})
    pl = sheet.place(sym, ref, x, y, fields=f, value=value)
    mapping = {}
    for key, net in pins.items():
        nums = [p.number for p in sym.unit_pins(1) if p.number == key] or \
               [p.number for p in sym.unit_pins(1) if p.name == key]
        if not nums:
            raise SystemExit(f"generator: {name}: no pin {key!r}")
        for nmb in nums:
            mapping[nmb] = net
    missing = [p.number for p in sym.unit_pins(1) if p.number not in mapping]
    if missing:
        raise SystemExit(f"generator: {ref} {name}: pins without a net: {missing}")
    sheet.connect_all(pl, mapping, stub=stub, collect=collect)
    bx0, by0, bx1, by1 = unit_box(sym, 1)
    l_, r_, t_, b_ = unit_extent(sym, 1, mapping)
    reach = getattr(pl, "reach", {})        # a rail moved out past its neighbours' labels
    l_, r_ = max(l_, reach.get(-1, 0.0)), max(r_, reach.get(1, 0.0))
    pl.bbox = (snap(x + bx0 - l_), snap(y + by0 - t_), snap(x + bx1 + r_), snap(y + by1 + b_))
    for tx0, ty, tx1, _ in getattr(pl, "texts", []):     # the reference and value beyond the body
        pl.bbox = (min(pl.bbox[0], snap_down(tx0)), min(pl.bbox[1], snap_down(ty - 1.27)),
                   max(pl.bbox[2], snap_up(tx1 + 1.27)), max(pl.bbox[3], snap_up(ty + 1.27)))
    return pl


def part(sheet, lib, name, x, y, pins, key=None, angle=0, value=None, extra=None, prefix=None, dnp=False,
         ref_at=None, val_at=None, stub=2.54, in_bom=True):
    """A discrete from a library symbol (FET, diode, TVS) with fields from the catalog's part KEY."""
    sym = library.load(lib, name)
    p = cat().parts[key] if key else {}
    ref = sheet.next_ref(prefix or p.get("kind", "U"))
    f = cat().fields(key, sheet.block) if key else {"Block": sheet.block}
    f.update(extra or {})
    shown = {"Spec": p["spec"]} if p.get("spec") else None
    pl = sheet.place(sym, ref, x, y, angle=angle, fields=f, shown=shown, value=value or p.get("value"), dnp=dnp,
                     ref_at=ref_at, val_at=val_at, **({} if in_bom else {"in_bom": False}))
    for k, net in pins.items():
        if net != "":                       # "": the caller wires this pin by hand
            sheet.connect(pl, k, net, stub)
    return pl


def divider(sheet, x, y, top, node, bottom, rtop, rbot, cff=None, cff_on="top", label_dx=12.7, flag_top=False):
    """A vertical divider hand-wired at x: rtop from `top` down to the node, rbot from the node to
    `bottom`; the node leaves to the right as a label. An optional feed-forward capacitor sits
    across the top or the bottom resistor, 7.62 mm to its right."""
    if cff and cff_on == "top":       # the node label clears the capacitor's text
        label_dx = max(label_dx, snap(7.62 + 1.27 + part_text(cff) + 2.54))
    # a capacitor across the top resistor with a rating line: the node one step lower, clear of it
    pitch = 12.7 if cff and cff_on == "top" and cat().parts[cff].get("spec") else 10.16
    t1, b1 = vpart(sheet, rtop, x, y, text="left")
    t2, b2 = vpart(sheet, rbot, x, y + pitch, text="left")
    if flag_top:             # a rail no output pin drives: its flag on a stub above the divider
        sheet.wire(t1, (t1[0], t1[1] - 7.62))
        sheet.attach(top, t1[0], t1[1] - 7.62, "up")
        sheet.flag_at(t1[0], t1[1] - 5.08, "right", 7.62)
    else:
        sheet.attach(top, t1[0], t1[1], "up")
    sheet.wire(b1, t2)
    yn = snap((b1[1] + t2[1]) / 2)
    sheet.junction(x, yn)
    sheet.wire((x, yn), (x + label_dx, yn))
    sheet.point(node, x + label_dx, yn, "right", "pas")
    if cff and cff_on == "bottom":    # the capacitor joins the bottom end: the symbol on a stub below
        sheet.wire(b2, (b2[0], b2[1] + 2.54))
        sheet.attach(bottom, b2[0], b2[1] + 2.54, "down")
    else:
        sheet.attach(bottom, b2[0], b2[1], "down")
    if cff:
        cx = x + 7.62
        cy = y if cff_on == "top" else y + pitch
        ct, cb = vpart(sheet, cff, cx, cy)
        end = t1 if cff_on == "top" else b2
        far = ct if cff_on == "top" else cb
        near = cb if cff_on == "top" else ct
        if abs(far[1] - end[1]) > 1e-6:
            sheet.wire(far, (cx, end[1]))
        sheet.wire((cx, end[1]), end)
        sheet.junction(*end)
        sheet.wire(near, (cx, yn))
        sheet.junction(cx, yn)
    return (x - 15.24, y - 3.81 - (15.24 if flag_top else 7.62), x + label_dx + len(node) * CHAR + 2.54,
            y + pitch + 3.81 + 6.35)


def net_text(net):
    """Horizontal space (mm) the label or power symbol of `net` takes beyond its wire end."""
    if net is None:
        return 1.27
    if net == "GND":
        return 2.54
    return len(net) * CHAR + 1.27


def part_text(key):
    """Width of the reference, value and spec text beside a vertical two-pin part."""
    p = cat().parts[key]
    return max(len(p["value"]), len(p.get("spec") or ""), 5) * CHAR + 2.032  # the pitch keeps 1.27 mm to the next plate


def side_collector(sheet, pl, keys, net, xoff):
    """Connector contacts on one side with one rail (VBUS, GND): each contact's wire runs out xoff
    past the pin end to one vertical collector clear of the signal labels, with one symbol at its
    end: a rail above the first contact, GND below the last (CRAFT-85, -171). The caller maps
    these contacts to "" in ic(). Returns the collector's x."""
    ends = []
    for k in keys:
        px, py = pl.pos(pl.pin(k))
        side = 1 if pl.out(pl.pin(k))[0] > 0 else -1
        xc = px + side * xoff
        sheet.wire((px, py), (xc, py))
        ends.append((xc, py))
    ys = sorted(y for _, y in ends)
    xc = ends[0][0]
    for y in ys[1:-1]:
        sheet.junction(xc, y)
    if net == "GND":
        if len(ys) > 1:
            sheet.junction(xc, ys[-1])
        sheet.wire((xc, ys[0]), (xc, ys[-1] + 5.08))
        sheet.power(net, xc, ys[-1] + 5.08)
    else:
        if len(ys) > 1:
            sheet.junction(xc, ys[0])
        sheet.wire((xc, ys[-1]), (xc, ys[0] - 5.08))
        sheet.power(net, xc, ys[0] - 5.08)
    return xc
