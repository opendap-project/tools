"""The field rules of the schematic craft check (sch-craft-check.py): a part's fields and their visibility
(CRAFT-140, CRAFT-143 to CRAFT-148) and its value's unit (CRAFT-141). bind(names) gives it the check script's
constants. Python 3.9."""
import os
import re

from sexpr import flag, hidden, kid, prop_text, props

# Bound from the check script (bind):
REQUIRED_FIELDS = SHOWN_FIELDS = None


def bind(names):
    """Take the check script's upper-case constants (its limits and sets, read from tools/craft/rules.toml)."""
    globals().update({k: v for k, v in names.items() if k.isupper()})


VALUE_UNIT = {"R": "Ω", "C": "F", "L": "H", "Y": "Hz"}
UNIT_VALUE = re.compile(r"^(0|[1-9]\d*)(\.\d+)? [pnµmkMG]?(Ω|F|H|Hz)$")
URL = re.compile(r"^https://\S+$")
CONSTRAINT = re.compile(r"^[A-Z][A-Z0-9]*(-[A-Z0-9]+)*-\d+( [A-Z][A-Z0-9]*(-[A-Z0-9]+)*-\d+)*$")


def value_problem(v, unit):
    """Why a passive's Value breaks CRAFT-141, or None: it must read "<number> <SI prefix><unit>"."""
    m = UNIT_VALUE.match(v)
    if m and m.group(3) == unit:
        return None
    if "\u2126" in v:
        return "use Ω (U+03A9), not the ohm sign U+2126"
    if "\u03bc" in v:
        return "use µ (U+00B5), not the Greek mu U+03BC"
    if re.match(r"^[\d.]+ ?u", v):
        return "use µ for micro, not u"
    if re.match(r"^[\d.]+[pnµmkMG]?(Ω|F|H|Hz)$", v):
        return "one space between the number and the unit"
    if m:
        return f"unit {m.group(3)} on a part that takes {unit}"
    example = {"Ω": "4.7 kΩ", "F": "100 nF", "H": "2.2 µH", "Hz": "24.576 MHz"}[unit]
    return f"number, space, SI prefix and unit, such as {example}"


def check_fields(s, sym, ref, pfx, where, c):
    """One placed part's fields on sheet s: required and filled (CRAFT-140), value unit (CRAFT-141), visibility
    (CRAFT-143), second source pairs (CRAFT-144), Block (CRAFT-145), Constraints (CRAFT-146), DNP (CRAFT-147) and
    simulation models (CRAFT-148)."""
    pr = props(sym)
    in_bom = flag(sym, "in_bom") if kid(sym, "in_bom") is not None else True
    on_board = flag(sym, "on_board") if kid(sym, "on_board") is not None else True
    required = [f for f in REQUIRED_FIELDS
                if (f not in ("Manufacturer", "MPN") or in_bom) and (f != "Footprint" or on_board)]
    for f in required:
        v = prop_text(sym, f, None)
        if v is None or not v.strip() or (f == "Datasheet" and v.strip() == "~" and in_bom):
            c["CRAFT-140"].fail(f"{where}: {ref} field {f} missing or empty")
    ds = prop_text(sym, "Datasheet", "")
    if in_bom and ds and ds != "~" and not URL.match(ds):
        c["CRAFT-140"].fail(f"{where}: {ref} Datasheet {ds!r} is not an https URL")
    v = prop_text(sym, "Value", "")
    if pfx in VALUE_UNIT and v.upper() != "DNP":
        problem = value_problem(v, VALUE_UNIT[pfx])
        if problem:
            c["CRAFT-141"].fail(f"{where}: {ref} value {v!r}: {problem}")
    for fname, p in pr.items():
        shown = not hidden(p)
        if fname in SHOWN_FIELDS and fname != "Spec" and not shown:
            c["CRAFT-143"].fail(f"{where}: {ref} {fname} hidden")
        if fname not in SHOWN_FIELDS and shown and p[2].strip():
            c["CRAFT-143"].fail(f"{where}: {ref} {fname} shown")
    if bool(prop_text(sym, "MPN_2")) != bool(prop_text(sym, "Manufacturer_2")):
        c["CRAFT-144"].fail(f"{where}: {ref} MPN_2 and Manufacturer_2 must come together")
    blk = prop_text(sym, "Block")
    if s.is_block and blk and blk != s.role:
        c["CRAFT-145"].fail(f"{where}: {ref} Block {blk!r} on the sheet of {s.role}")
    cons = prop_text(sym, "Constraints")
    if cons and not CONSTRAINT.match(cons):
        c["CRAFT-146"].fail(f"{where}: {ref} Constraints {cons!r} (space-separated IDs such as PCB-A-07)")
    if flag(sym, "dnp") and not prop_text(sym, "Alternate"):
        c["CRAFT-147"].fail(f"{where}: {ref} DNP in the base design without an Alternate field")
    lib_path = prop_text(sym, "Sim.Library")
    if lib_path and (os.path.isabs(lib_path) and "${" not in lib_path):
        c["CRAFT-148"].fail(f"{where}: {ref} Sim.Library {lib_path!r} is an absolute path")
