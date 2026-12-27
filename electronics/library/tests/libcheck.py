"""What the library suites share: the s-expression reader, the footprint and symbol geometry, the datasheet
pin tables, the part records and the symbol rules (test_library, test_symbols, test_footprints, test_lands)."""

from __future__ import annotations

import glob
import math
import os
import re
import tomllib

import libenv  # noqa: E402  the library under test (ODAP_LIBRARY_DATA, ODAP_LIBRARY_OUT)

HERE = libenv.DATA
import craftlimits  # noqa: E402
import generic  # noqa: E402,F401  re-exported for test_library
import kigen  # noqa: E402

# Tests never inherit a hook's GIT_* variables (HL-64): under pre-commit, git exports GIT_DIR, GIT_INDEX_FILE and
# others, and a fixture's git would act on the repository being committed.
for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]

ROOT = kigen.ROOT
import kicadcli  # noqa: E402  core/kicad: $KICAD_CLI, KiCad.app, PATH
KICAD_CLI = kicadcli.cli() or "kicad-cli"
EPS = 1e-4


# ---------------------------------------------------------------- s-expression reader

def parse(text):
    tokens = re.findall(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+', text)
    stack = [[]]
    for t in tokens:
        if t == "(":
            stack.append([])
        elif t == ")":
            done = stack.pop()
            stack[-1].append(done)
        elif t.startswith('"'):
            stack[-1].append(bytes(t[1:-1], "utf-8").decode("unicode_escape"))
        else:
            stack[-1].append(kigen.Sym(t))
    return stack[0][0]


def find(node, key):
    return [c for c in node if isinstance(c, list) and c and c[0] == key]


def one(node, key):
    f = find(node, key)
    return f[0] if f else None


def read_fp(path):
    n = parse(open(path).read())
    pads = []
    for p in find(n, "pad"):
        at, size = one(p, "at"), one(p, "size")
        layers = [str(x) for x in one(p, "layers")[1:]]
        pad = {"number": p[1], "kind": str(p[2]), "shape": str(p[3]),
               "at": (float(at[1]), float(at[2])), "size": (float(size[1]), float(size[2])),
               "layers": layers, "drill": one(p, "drill")}
        if pad["shape"] == "custom":
            custom_extent(pad, one(p, "primitives"))
        pads.append(pad)
    return n, pads


def custom_extent(pad, prims):
    """A custom pad's rings ((centre, inner, outer) in board coordinates) and its bounding box,
    anchor included, read from its primitives."""
    x0, y0 = pad["at"]
    a = pad["size"][0] / 2
    box = [x0 - a, y0 - a, x0 + a, y0 + a]
    pad["rings"] = []
    for c in find(prims, "gr_circle"):
        cx, cy = x0 + float(one(c, "center")[1]), y0 + float(one(c, "center")[2])
        r = math.hypot(x0 + float(one(c, "end")[1]) - cx, y0 + float(one(c, "end")[2]) - cy)
        w = float(one(c, "width")[1])
        pad["rings"].append(((cx, cy), r - w / 2, r + w / 2))
        box = [min(box[0], cx - r - w / 2), min(box[1], cy - r - w / 2), max(box[2], cx + r + w / 2), max(box[3], cy + r + w / 2)]
    for pl in find(prims, "gr_poly"):
        for xy in find(one(pl, "pts"), "xy"):
            x, y = x0 + float(xy[1]), y0 + float(xy[2])
            box = [min(box[0], x), min(box[1], y), max(box[2], x), max(box[3], y)]
    pad["bbox"] = tuple(box)


def is_copper_pad(p):
    """A pad that is a land of the part: copper on an outer layer with a mask opening, or the
    copper-only SMD pad of a solder-mask-defined land (its opening is a separate aperture pad with
    the same number and no copper, which is not a land)."""
    if p["kind"] == "np_thru_hole":
        return False
    if any(l in ("F.Cu", "*.Cu") for l in p["layers"]) and any("Mask" in l for l in p["layers"]):
        return True
    return p["kind"] == "smd" and p["layers"] == ["F.Cu"]


def rect_of(p, grow=0.0):
    if p.get("bbox"):
        b = p["bbox"]
        return (b[0] - grow, b[1] - grow, b[2] + grow, b[3] + grow)
    w, h = p["size"]
    if p["drill"] is not None:
        d = [float(x) for x in p["drill"][1:] if not str(x).isalpha()]
        if d:
            w, h = max(w, d[0]), max(h, d[-1])
    x, y = p["at"]
    return (x - w / 2 - grow, y - h / 2 - grow, x + w / 2 + grow, y + h / 2 + grow)


def seg_rect_dist(a, b, r):
    """Distance between segment a-b and the rectangle r (0 if they touch)."""
    def inside(p):
        return r[0] <= p[0] <= r[2] and r[1] <= p[1] <= r[3]
    if inside(a) or inside(b):
        return 0.0
    best = math.inf
    corners = [(r[0], r[1]), (r[2], r[1]), (r[2], r[3]), (r[0], r[3])]
    for i in range(4):
        c, d = corners[i], corners[(i + 1) % 4]
        best = min(best, seg_seg(a, b, c, d))
    return best


def box_gap(x, y, r):
    return math.hypot(max(r[0] - x, 0, x - r[2]), max(r[1] - y, 0, y - r[3]))


def next_to_pin1(centre, body, lands, first):
    """CRAFT-13 "next to pin 1", as the craft standard states it and the board craft check applies it
    (tools hardware/tools/craft/pin1.py): the mark's centre lies outside the body and nearer to the edge
    of pin 1's land than to the edge of any other land; pads on one land are one land.
    lands: [(number, (x0, y0, x1, y1))]."""
    x, y = centre
    if body[0] + 1e-6 < x < body[2] - 1e-6 and body[1] + 1e-6 < y < body[3] - 1e-6:
        return False
    merged = {}
    for number, r in lands:
        merged.setdefault(tuple(round(v, 4) for v in r), set()).add(number)
    own = [box_gap(x, y, r) for r, numbers in merged.items() if first in numbers]
    others = [box_gap(x, y, r) for r, numbers in merged.items() if first not in numbers]
    return bool(own) and all(min(own) < g - 1e-6 for g in others)


def seg_point(p, a, b):
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0 if L == 0 else max(0, min(1, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L))
    return math.hypot(p[0] - ax - t * dx, p[1] - ay - t * dy)


def seg_seg(a, b, c, d):
    def ccw(p, q, r):
        return (r[1] - p[1]) * (q[0] - p[0]) - (q[1] - p[1]) * (r[0] - p[0])
    if (ccw(a, c, d) * ccw(b, c, d) < 0) and (ccw(a, b, c) * ccw(a, b, d) < 0):
        return 0.0
    return min(seg_point(a, c, d), seg_point(b, c, d), seg_point(c, a, b), seg_point(d, a, b))


# ---------------------------------------------------------------- datasheet pin tables

PIN_TABLE_KEYS = {"datasheet_rev", "cite", "pins"}


def pin_table_path(part):
    """generator/parts/<key>/pins/<part>.toml, next to the part's own data file."""
    d, f = os.path.split(part["_path"])
    return os.path.join(d, "pins", f)


def pin_table_errors(data, part):
    """Schema of a pin table file: datasheet_rev (the part's), cite (a page, table or drawing
    sheet), and [pins] mapping each pin number to its name, both non-empty strings."""
    errs = []
    if set(data) != PIN_TABLE_KEYS:
        errs.append("keys %s, expected %s" % (sorted(data), sorted(PIN_TABLE_KEYS)))
    if data.get("datasheet_rev") != part["part"].get("datasheet_rev"):
        errs.append("datasheet_rev differs from the part's")
    cite = data.get("cite")
    if not isinstance(cite, str) or not re.search(r"\bpp?\. \d|\bsheet \d|SCHEMATIC", cite):
        errs.append("cite names no page, table or drawing sheet: %r" % cite)
    pins = data.get("pins")
    if not isinstance(pins, dict) or not pins:
        errs.append("no [pins]")
    else:
        for n, name in pins.items():
            if not (n.strip() and isinstance(name, str) and name.strip()):
                errs.append("pin %r: empty number or name" % n)
    return errs


def load_pin_table(part):
    path = pin_table_path(part)
    if not os.path.exists(path):
        return None, path
    with open(path, "rb") as fh:
        return tomllib.load(fh), path


def norm(s):
    return re.sub(r"\s+", "", s.replace("~{", "").replace("}", "").replace("−", "-")).upper()


# ---------------------------------------------------------------- lifecycle and second sources (PLIB-003)

# The parts whose lifecycle or second sources were recorded when the fields were introduced
# (2026-10-27); each must keep the field. The data says "Not stated" or [] when the source said none.
LIFECYCLE_EXPECTED = {"SN74AUC1G74DCUR", "SN74LVC2G66DCUR", "TPS6286910CRQYR", "K4UBE3D4AB-MGCL"}
SECOND_SOURCES_EXPECTED = {"70-9258-001-120-006", "LBES5PL2EL-923", "NSC5083D-22.5792M", "SJ2-35954D-SMT-TR",
                           "LMR33630CRNXR", "SN74AUC1G74DCUR", "SN74AXC1T45DCKR", "SN74LVC2G66DCUR",
                           "TPS6286910CRQYR", "MT53E1G32D2FW-046 IT:C"}


# Product content the library data must not carry: BOM lines and versions, product ADRs, the
# T1's use of a part, a BOM's chosen alternative, a read of a board's files.
PRODUCT_CONTENT = re.compile(r"\bBOM v\d|\bBOM line|\bboard ADR\b|\bthe T1\b|\bOpenDAP T1\b|\bT1 (board|main board|pinout)"
                             r"|^second_source\s*=|\bboard_pinout\b")


def part_record_errors(pt):
    """Schema of [part] lifecycle = {status, source, read, note?} (source and read may be left out
    only with status "Not stated") and second_sources = [{part, note?}, ...] ([] = none found)."""
    errs = []
    lc = pt.get("lifecycle")
    if lc is not None:
        if not isinstance(lc, dict) or not set(lc) <= {"status", "source", "read", "note"}:
            errs.append("lifecycle: keys status, source, read, note")
        else:
            if not str(lc.get("status", "")).strip():
                errs.append("lifecycle: no status")
            if lc.get("status") != "Not stated":
                if not str(lc.get("source", "")).strip():
                    errs.append("lifecycle: no source")
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(lc.get("read", ""))):
                    errs.append("lifecycle: read is not a YYYY-MM-DD date")
    ss = pt.get("second_sources")
    if ss is not None:
        if not isinstance(ss, list):
            errs.append("second_sources: a list")
        else:
            for e in ss:
                if not isinstance(e, dict) or not set(e) <= {"part", "note"} or not str(e.get("part", "")).strip():
                    errs.append("second_sources: entries are {part, note?}: %r" % (e,))
    return errs


def all_part_records():
    """[part] tables of every generator part: generator/parts/ and generator/bga/."""
    out = [p["part"] for p in PARTS]
    for path in sorted(glob.glob(os.path.join(libenv.DATA, "bga", "*", "*.toml"))):
        with open(path, "rb") as fh:
            out.append(tomllib.load(fh)["part"])
    return out


# ---------------------------------------------------------------- tests

PARTS = kigen.load_parts()


def fp_path(part):
    return os.path.join(ROOT, "footprints", part["part"]["library"] + ".pretty",
                        part["footprint"]["name"] + ".kicad_mod")


def sym_of(part):
    lib = parse(open(os.path.join(ROOT, "symbols", part["part"]["library"] + ".kicad_sym")).read())
    name = part["part"].get("symbol", part["part"]["mpn"])
    for s in find(lib, "symbol"):
        if s[1] == name:
            return s
    return None


def sym_pins(sym):
    pins = []
    for unit in find(sym, "symbol"):
        for p in find(unit, "pin"):
            at = one(p, "at")
            pins.append({"type": str(p[1]), "at": (float(at[1]), float(at[2])),
                         "name": one(p, "name")[1], "number": one(p, "number")[1]})
    return pins



PREFIXES = {"R", "C", "L", "FB", "D", "Q", "U", "J", "P", "SW", "Y", "F", "BT", "H", "JP", "K", "T", "M",
            "LS", "MK", "AE", "RN", "RT", "RV", "TP", "FL", "DS", "A", "Z", "NT", "FID"}
UNIT_MAX_PINS = craftlimits.limit("CRAFT-126", "unit_pins_max")
_LEN = [craftlimits.limit("CRAFT-121", k) for k in ("pin_length_min_mm", "pin_length_step_mm", "pin_length_max_mm")]
PIN_LENGTHS = tuple(round(_LEN[0] + k * _LEN[1], 4) for k in range(round((_LEN[2] - _LEN[0]) / _LEN[1]) + 1))  # CRAFT-121


def pin_length_for(numbers):
    """CRAFT-121 as kigen.pin_length and bga.pin_length apply it."""
    return min(2.54 + 1.27 * (max([len(n) for n in numbers] + [1]) - 1), 7.62)

BAD_SYMBOL = """(kicad_symbol_lib (version 20251024) (generator "fixture")
 (symbol "Bad" (property "Reference" "X" (at 0 0 0))
  (symbol "Bad_1_1"
   (pin passive line (at -3.81 0 0) (length 2.54) (name "1") (number "1"))
   (pin passive line (at 3.81 0 180) (length 2.54) (name "2") (number "2"))
   (pin passive line (at 0 -5.08 90) (length 2.54) (hide yes) (name "3") (number "3")))
  (symbol "Bad_2_1"
%s)))
""" % "\n".join("   (pin passive line (at -5.08 %s 0) (length 2.54) (name \"P\") (number \"%d\"))"
                % (-2.54 * k, 100 + k) for k in range(65))


def symbol_findings(lib):
    """Findings of CRAFT-121, -122, -125, -126 and -130 on a parsed symbol library: [(rule, text)]."""
    out = []
    for sym in find(lib, "symbol"):
        name = sym[1]
        ref = next((str(p[2]) for p in find(sym, "property") if p[1] == "Reference"), "")
        pfx = re.match(r"[A-Z]*", ref).group(0)
        if pfx not in PREFIXES:
            out.append(("CRAFT-130", "%s: reference prefix %r" % (name, ref)))
        units = {}
        for sub in find(sym, "symbol"):
            unit = int(str(sub[1]).rsplit("_", 2)[1])
            units.setdefault(unit, []).extend(find(sub, "pin"))
        common = units.pop(0, [])
        pins = common + [p for u in units.values() for p in u]
        grid = 2.54 if len(pins) > 2 else 1.27
        for p in pins:
            at = one(p, "at")
            num_ = one(p, "number")[1]
            for v in (float(at[1]), float(at[2])):
                if abs(v / grid - round(v / grid)) > 1e-4:
                    out.append(("CRAFT-122", "%s pin %s at (%s, %s) off the %s mm grid" % (name, num_, at[1], at[2], grid)))
                    break
            hide = one(p, "hide")  # (hide yes), or the bare atom of older files
            if hide is not None and (len(hide) == 1 or str(hide[1]) == "yes") or \
                    "hide" in [str(x) for x in p if not isinstance(x, list)]:
                out.append(("CRAFT-125", "%s pin %s hidden" % (name, num_)))
        if len(pins) > 2:  # KLC S4.1: two-pin discretes keep KiCad's short pins
            lengths = {round(float(one(p, "length")[1]), 4) for p in pins}
            want = round(pin_length_for([str(one(p, "number")[1]) for p in pins]), 4)
            if lengths != {want}:
                out.append(("CRAFT-121", "%s: pin lengths %s, want %s" % (name, sorted(lengths), want)))
        for u, up in sorted(units.items()):
            if len(common) + len(up) > UNIT_MAX_PINS:
                out.append(("CRAFT-126", "%s unit %d: %d pins" % (name, u, len(common) + len(up))))
    return out
