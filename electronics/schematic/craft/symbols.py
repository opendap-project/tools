"""The symbol rules of the schematic craft check (sch-craft-check.py), applied to one library symbol: pins, grid,
types, sides, units, body, text, prefixes and fields (CRAFT-121 to CRAFT-131, CRAFT-140). bind(names) gives it the
check script's constants. Python 3.9."""
import re

from fields import URL
from sexpr import flag, fmt, kid, kids, on_grid, prop_text, props, text_size, val, xy

# Bound from the check script (bind):
BODY_STROKE = BUS_PIN = GROUND = PASSIVE_PREFIXES = PIN_GRID = PIN_LENGTHS = PREFIXES = SYM_TEXT = SYM_TEXT_MIN = \
    TWO_PIN_GRID = UNIT_MAX_PINS = None


def bind(names):
    """Take the check script's upper-case constants (its limits and sets, read from tools/craft/rules.toml)."""
    globals().update({k: v for k, v in names.items() if k.isupper()})


def ref_prefix(ref):
    m = re.match(r"#?([A-Za-z]+)", ref or "")
    return m.group(1).upper() if m else ""


def lib_units(sym):
    """Units of a library symbol: {unit number: [pins]}; unit 0 is common to all units."""
    units = {}
    for sub in kids(sym, "symbol"):
        m = re.search(r"_(\d+)_(\d+)$", sub[1])
        unit = int(m.group(1)) if m else 0
        units.setdefault(unit, []).extend(kids(sub, "pin"))
    return units


def lib_pins(sym):
    return [p for pins in lib_units(sym).values() for p in pins]


def lib_body_rects(sym):
    out = []
    for sub in kids(sym, "symbol"):
        out += kids(sub, "rectangle")
    return out


def pin_side(pin):
    """Side of the body the pin sits on: KiCad's pin angle points from the connection to the body."""
    a = round(xy(pin)[2]) % 360
    return {0: "left", 180: "right", 90: "bottom", 270: "top"}.get(a, "angled")


def pin_name(pin):
    n = kid(pin, "name")
    return n[1] if n is not None else ""


def check_symbol(name, sym, c, generic_ok=True):
    """Run the symbol rules on one library symbol; c is a Checks map. Returns nothing."""
    is_power = flag(sym, "power")
    ref = prop_text(sym, "Reference", "")
    pfx = ref_prefix(ref)
    pins = lib_pins(sym)
    if is_power or ref.startswith("#"):
        for p in pins:
            if flag(p, "hide"):
                c["CRAFT-125"].fail(f"{name}: power symbol pin hidden (KLC S7.1: visible since KiCad 8)")
        return
    if pfx not in PREFIXES:
        c["CRAFT-130"].fail(f"{name}: reference prefix {ref!r} not in the set")
    lengths = set()
    for p in pins:
        x, y, _ = xy(p)
        num = val(p, "number", "?")
        length = float(val(p, "length", "0"))
        lengths.add(round(length, 3))
        g = PIN_GRID if len(pins) > 2 else TWO_PIN_GRID  # two-pin discretes: 1.27 mm, as KiCad's own (KLC S4.1)
        if not (on_grid(x, g) and on_grid(y, g)):
            c["CRAFT-122"].fail(f"{name} pin {num}: connection point {fmt(x, y)} off the {g} mm grid")
        if flag(p, "hide"):
            c["CRAFT-125"].fail(f"{name} pin {num} ({pin_name(p)}): hidden")
        ptype = p[1] if len(p) > 1 else "?"
        if ptype == "unspecified":
            c["CRAFT-124"].fail(f"{name} pin {num} ({pin_name(p)}): electrical type unspecified")
        if pfx in PASSIVE_PREFIXES and ptype != "passive":
            c["CRAFT-124"].fail(f"{name} pin {num}: {ptype} on a passive part (must be passive)")
        side = pin_side(p)
        nm = pin_name(p)
        if ptype == "power_in" and GROUND.match(nm) and side != "bottom":
            c["CRAFT-123"].fail(f"{name} pin {num} ({nm}): ground pin on the {side}, not the bottom")
        elif ptype == "power_in" and not GROUND.match(nm) and side not in ("top", "left"):
            c["CRAFT-123"].fail(f"{name} pin {num} ({nm}): supply input on the {side} (top, or left for a converter)")
        elif ptype == "power_out" and side not in ("right", "top"):
            c["CRAFT-123"].fail(f"{name} pin {num} ({nm}): supply output on the {side} (right)")
        bus = bool(BUS_PIN.match(re.sub(r"~\{|\}", "", nm)))
        black_box = len(pins) > 2 and pfx not in PASSIVE_PREFIXES + ("J", "P", "TP")
        if black_box and ptype == "input" and side == "right" and not bus:
            c["CRAFT-127"].fail(f"{name} pin {num} ({nm}): input on the right")
        if black_box and ptype in ("output", "open_collector", "open_emitter") and side == "left" and not bus:
            c["CRAFT-127"].fail(f"{name} pin {num} ({nm}): output on the left")
        for part in ("name", "number"):
            node = kid(p, part)
            s = text_size(node) if node is not None else None
            if s is not None and not (abs(s - SYM_TEXT) < 1e-3 or (SYM_TEXT_MIN - 1e-3 <= s < SYM_TEXT)):
                c["CRAFT-129"].fail(f"{name} pin {num}: {part} text {s} mm")
    sized = pfx not in PASSIVE_PREFIXES and len(pins) > 2  # KLC S4.1: short pins on simple discretes
    if sized and len(lengths) > 1:
        c["CRAFT-121"].fail(f"{name}: {len(lengths)} pin lengths {sorted(lengths)} (one per symbol)")
    for length in lengths:
        if sized and length not in PIN_LENGTHS:
            c["CRAFT-121"].fail(f"{name}: pin length {length} mm not in {PIN_LENGTHS}")
    for unit, upins in lib_units(sym).items():
        if len(upins) > UNIT_MAX_PINS:
            c["CRAFT-126"].fail(f"{name} unit {unit}: {len(upins)} pins (at most {UNIT_MAX_PINS}; split by function)")
    for r in lib_body_rects(sym):
        st = kid(r, "stroke")
        w = float(val(st, "width", "0")) if st is not None else 0.0
        fill = val(kid(r, "fill"), "type", "none") if kid(r, "fill") is not None else "none"
        big = abs(float(kid(r, "start")[1]) - float(kid(r, "end")[1])) > 2.54
        if big and len(pins) > 2 and pfx not in PASSIVE_PREFIXES + ("J", "P", "TP"):
            if abs(w - BODY_STROKE) > 1e-3:
                c["CRAFT-128"].fail(f"{name}: body stroke {w} mm (KLC S3.3: {BODY_STROKE} mm)")
            if fill != "background":
                c["CRAFT-128"].fail(f"{name}: black-box body fill {fill!r} (KLC S3.3: background)")
    for fname, p in props(sym).items():
        s = text_size(p)
        if fname in ("Reference", "Value") and s is not None and abs(s - SYM_TEXT) > 1e-3:
            c["CRAFT-129"].fail(f"{name}: {fname} text {s} mm")
    if "_US" in name.split(":")[-1]:
        c["CRAFT-131"].fail(f"{name}: US graphic form; OpenDAP draws IEC 60617 forms")
    ds = prop_text(sym, "Datasheet", "")
    desc = prop_text(sym, "Description", "")
    if not desc:
        c["CRAFT-140"].fail(f"{name}: library symbol without a Description")
    if pfx not in PASSIVE_PREFIXES and pfx not in ("TP", "H", "FID", "FD", "NT", "JP") and not URL.match(ds or ""):
        if not (generic_ok and ds in ("~", "") and not prop_text(sym, "Footprint", "")):
            c["CRAFT-140"].fail(f"{name}: Datasheet {ds!r} is not an https URL")
