"""The symbol writer of kigen.py: pin placement by side and unit, pin lengths and body sizes on the 2.54 mm
grid (craft standard §9.3)."""

from __future__ import annotations

import math

from craftlimits import limit
from kisexpr import GENERATOR, S, Sym, dump, num

SYM_VERSION = "20251024"
G = limit("CRAFT-122", "pin_grid_mm")  # symbol grid
PIN_LEN = limit("CRAFT-121", "pin_length_min_mm")  # the base length; pin_length() adds to it for long pin numbers
PIN_STEP = limit("CRAFT-121", "pin_length_step_mm")
PIN_LEN_MAX = limit("CRAFT-121", "pin_length_max_mm")


def pin_length(numbers):
    """One pin length per symbol (CRAFT-121): 2.54 mm, plus 1.27 mm per pin-number character beyond
    the first (a stroke-font character is about 1.1 mm at 1.27 mm), at most 7.62 mm. The number sits
    centred on its pin, so this keeps it about 0.15 mm or more clear of a no-connect flag (a
    1.22 mm cross) on the pin end; at 2.54 mm a two-digit number met the flag (visual review,
    2026-10-26)."""
    longest = max([len(str(s)) for s in numbers] + [1])
    return min(PIN_LEN + PIN_STEP * (longest - 1), PIN_LEN_MAX)


def grid_pad(length):
    """What a body half-size grows by so that the pin ends, a pin length away, stay on the 2.54 mm
    grid (CRAFT-122) when the length is an odd multiple of 1.27 mm."""
    return round((-length) % G, 6) % G


PIN_TYPES = {"input", "output", "bidirectional", "tri_state", "passive", "free", "unspecified",
             "power_in", "power_out", "open_collector", "open_emitter", "no_connect"}


def text_len(s):
    return len(s.replace("~{", "").replace("}", "")) * 1.27 * 0.75


def side_of(p):
    if p.get("side"):
        return p["side"]
    if p["type"] == "power_in":
        return "bottom" if "GND" in p["name"].upper() or p["name"].upper().startswith("VSS") else "top"
    return "right" if p["type"] in ("output", "power_out", "open_collector", "open_emitter", "tri_state") else "left"


def pin_node(p, x, y, ang, length=PIN_LEN):
    return S("pin", Sym(p["type"]), Sym("line"), S("at", num(x), num(y), ang), S("length", num(length)),
             S("name", p["name"], S("effects", S("font", S("size", 1.27, 1.27)))),
             S("number", p["number"], S("effects", S("font", S("size", 1.27, 1.27)))))


def unit_body(pins, length=PIN_LEN):
    """Rectangle half-sizes and pin nodes of one unit: inputs left, outputs right, supplies top,
    grounds bottom, pins on the 2.54 mm grid (KLC S4.1, S4.2)."""
    sides = {"left": [], "right": [], "top": [], "bottom": []}
    for p in pins:
        if p["type"] not in PIN_TYPES:
            raise ValueError("pin %s: bad type %s" % (p["number"], p["type"]))
        sides[side_of(p)].append(p)

    def slots(lst):
        out, k = [], 0
        for p in lst:
            if p.get("gap") and out:
                k += 1
            out.append((k, p))
            k += 1
        return out, k
    sl = {s: slots(v) for s, v in sides.items()}
    rows = max(sl["left"][1], sl["right"][1], 1)
    cols = max(sl["top"][1], sl["bottom"][1], 0)
    lw = max([text_len(p["name"]) for p in sides["left"]] + [0])
    rw = max([text_len(p["name"]) for p in sides["right"]] + [0])
    top_res = max([text_len(p["name"]) for p in sides["top"]] + [-G]) + G
    bot_res = max([text_len(p["name"]) for p in sides["bottom"]] + [-G]) + G
    width = max(lw + rw + 2 * G, (cols + 1) * G, 4 * G)
    width = math.ceil(width / (2 * G)) * 2 * G
    height = top_res + bot_res + (rows + 2) * G
    height = math.ceil(height / (2 * G)) * 2 * G
    hw, hh = width / 2 + grid_pad(length), height / 2 + grid_pad(length)
    pn = []
    # left and right: pins from the top down, below the top pins' names
    spare = height - top_res - bot_res - (rows - 1) * G
    top_y = math.floor((hh - top_res - spare / 2) / G + 1e-9) * G
    for side, x, ang in (("left", -hw - length, 0), ("right", hw + length, 180)):
        for k, p in sl[side][0]:
            y = round(round((top_y - k * G) / 1.27) * 1.27, 4)
            pn.append(pin_node(p, x, y, ang, length))
    for side, y, ang in (("top", hh + length, 270), ("bottom", -hh - length, 90)):
        lst, cnt = sl[side]
        for k, p in lst:
            # centred on x = 0 and on the 2.54 mm grid (CRAFT-122): an odd count has a pin at 0, an
            # even count leaves 0 empty (-2.54, 2.54 for two pins) instead of landing on ±1.27
            slot = k - cnt // 2
            if cnt % 2 == 0 and slot >= 0:
                slot += 1
            pn.append(pin_node(p, slot * G, y, ang, length))
    return hw, hh, bool(sides["top"]), pn


def symbol(part):
    pt = part["part"]
    name = pt.get("symbol", pt["mpn"])
    units = part.get("units") or [{"name": ""}]
    bodies = []
    length = pin_length(p["number"] for p in part["pins"])
    for i, u in enumerate(units, 1):
        pins = [p for p in part["pins"] if p.get("unit", 1) == i]
        if not pins:
            raise ValueError("%s: unit %d has no pins" % (name, i))
        bodies.append((u, unit_body(pins, length)))
    if any(not 1 <= p.get("unit", 1) <= len(units) for p in part["pins"]):
        raise ValueError("%s: pin with an undefined unit" % name)
    hw, hh, top, _ = bodies[0][1]
    bottom = any(side_of(p) == "bottom" for p in part["pins"] if p.get("unit", 1) == 1)
    ty = hh + (length + 1.27 if top else 1.27)
    vy = -hh - (length + 2.54 if bottom else 1.27)
    fpname = "%s:%s" % (pt["library"], part["footprint"]["name"])

    def prop(k, v, at, hide=True, justify=None):
        eff = S("effects", S("font", S("size", 1.27, 1.27)))
        if justify:
            eff.append(S("justify", Sym(justify)))
        return S("property", k, v, S("at", num(at[0]), num(at[1]), 0),
                 *([S("hide", Sym("yes"))] if hide else []), eff)
    n = S("symbol", name, S("pin_names", S("offset", 1.016)), S("exclude_from_sim", Sym("no")),
          S("in_bom", Sym("yes")), S("on_board", Sym("yes")),
          prop("Reference", pt.get("reference", "U"), (-hw, ty), False, "left"),
          prop("Value", name, (-hw, vy), False, "left"),
          prop("Footprint", fpname, (0, 0)),
          prop("Datasheet", pt.get("datasheet", ""), (0, 0)),
          prop("Description", pt.get("description", ""), (0, 0)),
          prop("Manufacturer", pt["manufacturer"], (0, 0)),
          prop("MPN", pt["mpn"], (0, 0)))
    if len(units) > 1:
        n.append(prop("ki_locked", "", (0, 0)))
    n.append(prop("ki_keywords", pt.get("keywords", ""), (0, 0)))
    n.append(prop("ki_fp_filters", part["footprint"]["name"] + "*", (0, 0)))
    for i, (u, (uw, uh, _, pn)) in enumerate(bodies, 1):
        sub = S("symbol", "%s_%d_1" % (name, i))
        if u.get("name"):
            sub.append(S("unit_name", u["name"]))
        sub.append(S("rectangle", S("start", num(-uw), num(uh)), S("end", num(uw), num(-uh)),
                     S("stroke", S("width", 0.254), S("type", Sym("default"))),
                     S("fill", S("type", Sym("background")))))
        sub += pn
        n.append(sub)
    n.append(S("embedded_fonts", Sym("no")))
    return n


def symbol_lib(parts):
    n = S("kicad_symbol_lib", S("version", Sym(SYM_VERSION)), S("generator", GENERATOR),
          S("generator_version", "10.0"))
    for p in sorted(parts, key=lambda p: p["part"].get("symbol", p["part"]["mpn"])):
        n.append(symbol(p))
    return dump(n) + "\n"
