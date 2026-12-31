"""The data checks that need no KiCad, run by `odw library kigen --check` (HL-138) and the library suites: the
datasheet pin tables (`parts/<key>/pins/<part>.toml`) against their part, and the [part] lifecycle and second-source
records (PLIB-003) of every part, BGA parts included, and the part records of `records/` (a part a design places with a
generic symbol on a land or a stock footprint, which has no generator data to carry them). A malformed land or envelope
is refused when kigen loads it."""

import glob
import os
import re
import tomllib

PIN_TABLE_KEYS = {"datasheet_rev", "cite", "pins"}
# A part record (records/<key>/<part>.toml) holds one [part] table with these [part] fields of the generator data
# and no others: identity, the orderable codes, the datasheet, lifecycle and second sources (both required), notes.
RECORD_KEYS = {"mpn", "manufacturer", "orderable", "datasheet", "datasheet_rev", "lifecycle", "second_sources", "notes"}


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


def pin_findings(part):
    """The part's symbol pins against its datasheet pin table: [] when they agree."""
    table, path = load_pin_table(part)
    if part["part"].get("sheet_pins", "").startswith("none:"):
        return [f"{path}: exists but the part says sheet_pins = none"] if table is not None else []
    if table is None:
        return [f"{path}: no pin table: write it or set sheet_pins = \"none: <reason>\""]
    errs = [f"{path}: {e}" for e in pin_table_errors(table, part)]
    if errs:
        return errs
    table = table["pins"]
    # pins the table does not list (switch and shell terminals) carry not_in_sheet with the reason
    mine = {p.get("sheet_number", p["number"]): p.get("sheet_name", p["name"])
            for p in part["pins"] if not p.get("not_in_sheet")}
    if sorted(mine) != sorted(table):
        return [f"{path}: pin numbers differ from the part's: {sorted(set(mine) ^ set(table))}"]
    return [f"{path}: pin {n}: {name!r} differs from {table[n]!r}" for n, name in mine.items()
            if norm(name) != norm(table[n])]


def part_record_errors(pt, required=False):
    """Schema of [part] lifecycle = {status, source, read, note?} (source and read may be left out
    only with status "Not stated"), second_sources = [{part, note?}, ...] ([] = none found) and orderable = [code, ...]
    (the full ordering codes, when the BOM orders the part by more than its mpn). With `required`
    (every generator and BGA part, P-58) both fields must be present."""
    errs = []
    if required:
        if "lifecycle" not in pt:
            errs.append("lifecycle: missing (PLIB-003)")
        if "second_sources" not in pt:
            errs.append("second_sources: missing ([] when none is named)")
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
    od = pt.get("orderable")      # the full codes a BOM orders the part by, when they differ from the mpn
    if od is not None and (not isinstance(od, list) or not od
                           or not all(isinstance(c, str) and c.strip() and c == c.strip() for c in od)):
        errs.append("orderable: a list of non-empty codes")
    ss = pt.get("second_sources")
    if ss is not None:
        if not isinstance(ss, list):
            errs.append("second_sources: a list")
        else:
            for e in ss:
                if not isinstance(e, dict) or not set(e) <= {"part", "note"} or not str(e.get("part", "")).strip():
                    errs.append("second_sources: entries are {part, note?}: %r" % (e,))
    return errs


def record_errors(data, generator_mpns):
    """Schema of a part record: one [part] table with RECORD_KEYS only, mpn and manufacturer set, lifecycle and
    second_sources present and valid (part_record_errors), for a part that has no generator data (`generator_mpns`)."""
    if set(data) != {"part"} or not isinstance(data.get("part"), dict):
        return ["record: one [part] table and nothing else"]
    pt = data["part"]
    errs = []
    if not set(pt) <= RECORD_KEYS:
        errs.append("record: keys %s only, not %s" % (sorted(RECORD_KEYS), sorted(set(pt) - RECORD_KEYS)))
    for key in ("mpn", "manufacturer"):
        if not str(pt.get(key, "")).strip():
            errs.append(f"record: no {key}")
    for key in ("lifecycle", "second_sources"):
        if key not in pt:
            errs.append(f"record: no {key}")
    if pt.get("mpn") in generator_mpns:
        errs.append("record: %s already has generator data, which carries its lifecycle" % pt.get("mpn"))
    return errs + part_record_errors(pt)


def records(data):
    """(path, data) of every part record under data/records/."""
    out = []
    for path in sorted(glob.glob(os.path.join(data, "records", "*", "*.toml"))):
        with open(path, "rb") as fh:
            out.append((path, tomllib.load(fh)))
    return out


SERIES_KEYS = {"name", "manufacturer", "codes", "datasheet", "lifecycle", "notes"}
SERIES_CODE = re.compile(r"[A-Z0-9][A-Z0-9.,/-]{3,}\*")


def series_errors(data):
    """Schema of a series record (data/series/<maker>/<name>.toml): one [series] table with SERIES_KEYS only; name,
    manufacturer and datasheet (the parts/manifest.toml file id of the series datasheet) set; codes a list of
    ordering-code prefixes, each four characters or more and one trailing "*" (the readiness check takes a series
    only for an MPN that starts with one, of the same manufacturer); lifecycle as a part record's."""
    if set(data) != {"series"} or not isinstance(data.get("series"), dict):
        return ["series: one [series] table and nothing else"]
    st = data["series"]
    errs = []
    if not set(st) <= SERIES_KEYS:
        errs.append("series: keys %s only, not %s" % (sorted(SERIES_KEYS), sorted(set(st) - SERIES_KEYS)))
    for k in ("name", "manufacturer", "datasheet"):
        if not isinstance(st.get(k), str) or not st[k].strip():
            errs.append(f"series: no {k}")
    codes = st.get("codes")
    if not isinstance(codes, list) or not codes or not all(isinstance(c, str) and SERIES_CODE.fullmatch(c) for c in codes):
        errs.append("codes: a list of ordering-code prefixes, 4 characters or more, each ending in one *: %r" % (codes,))
    return errs + part_record_errors({k: v for k, v in st.items() if k == "lifecycle"})


def series_overlaps(items):
    """Errors for two series of one manufacturer whose code prefixes overlap (one starts the other): an MPN would
    have two series. items: (path, data)."""
    seen, errs = [], []
    for path, data in items:
        st = data.get("series") or {}
        maker = str(st.get("manufacturer", "")).strip().upper()
        for code in st.get("codes") or []:
            if not isinstance(code, str):
                continue
            for opath, omaker, ocode in seen:
                a, b = code.rstrip("*"), ocode.rstrip("*")
                if maker == omaker and (a.startswith(b) or b.startswith(a)):
                    errs.append(f"{path}: code {code} overlaps {ocode} of {opath}")
            seen.append((path, maker, code))
    return errs


def series(data):
    """(path, data) of every series record under data/series/."""
    out = []
    for path in sorted(glob.glob(os.path.join(data, "series", "*", "*.toml"))):
        with open(path, "rb") as fh:
            out.append((path, tomllib.load(fh)))
    return out


def bga_records(data):
    """(path, [part] table) of every BGA part under data/bga/."""
    out = []
    for path in sorted(glob.glob(os.path.join(data, "bga", "*", "*.toml"))):
        with open(path, "rb") as fh:
            out.append((path, tomllib.load(fh)["part"]))
    return out


def findings(parts, data, everything=True):
    """Every data finding for the kigen parts and, with `everything` (no part named on the command line), the
    pin tables without a part and the BGA parts under `data`; `path: message` each."""
    out = []
    known = set()
    for part in parts:
        known.add(pin_table_path(part))
        out += pin_findings(part)
        out += [f"{part['_path']}: {e}" for e in part_record_errors(part["part"], required=True)]
    if not everything:
        return out
    for path in sorted(glob.glob(os.path.join(data, "parts", "*", "pins", "*.toml"))):
        if path not in known:
            out.append(f"{path}: pin table without a part data file")
    gen = {part["part"].get("mpn") for part in parts}
    for path, pt in bga_records(data):
        gen.add(pt.get("mpn"))
        out += [f"{path}: {e}" for e in part_record_errors(pt, required=True)]
    for path, rec in records(data):
        out += [f"{path}: {e}" for e in record_errors(rec, gen)]
    items = series(data)
    for path, rec in items:
        out += [f"{path}: {e}" for e in series_errors(rec)]
    return out + series_overlaps(items)
