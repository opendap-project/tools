"""The checks of one BOM line, each returning (state, reason) for the evaluation matrix (core odw.evaluate).

A line is what the fab package's BOM groups: the parts of the board in the BOM, grouped by Value, Footprint and MPN
(`odw pcb fab`, kicad-cli sch export bom --group-by Value,Footprint,MPN). States are the matrix engine's: pass,
warning, fail, unverified, n/a. Every rule and its source is in docs/specs/assembly-readiness.md.
"""
import fnmatch
import math
import os

from libsidx import key

ACTIVE = ("active", "production", "in production", "mass production", "active, production")
ENDING = ("nrnd", "not recommended", "eol", "end of life", "obsolete", "last time buy", "discontinued", "ltb",
          "inactive", "not active", "out of production", "no longer")
ORIGIN_TOL = 0.01      # mm: the anchor equals the body centre up to the board file's rounding
GENERIC = ("R_", "C_")  # generic resistors and capacitors chosen by value keep no part record (libs PLIB-003)


def _generic(line):
    return line["fp"].startswith(GENERIC)


def mpn(line):
    parts = line["parts"]
    no_mpn = [p["ref"] for p in parts if not p["mpn"]]
    no_mfr = [p["ref"] for p in parts if not p["manufacturer"]]
    if no_mpn or no_mfr:
        miss = ([f"no MPN: {', '.join(no_mpn)}"] if no_mpn else []) + ([f"no Manufacturer: {', '.join(no_mfr)}"] if no_mfr else [])
        return "fail", "; ".join(miss) + " (turn-key assembly orders by Manufacturer and MPN)"
    makers = sorted({p["manufacturer"] for p in parts})
    if len(makers) > 1:
        return "fail", f"one MPN, several manufacturers: {', '.join(makers)}"
    return "pass", f"{makers[0]} {line['mpn']}"


def lifecycle(line, libs):
    rec = libs.lifecycle.get(key(line["mpn"])) if line["mpn"] else None
    series = None if rec else libs.series_of(line)
    if series:
        code, srec = series
        lc = srec.get("lifecycle") or {"status": "Not stated"}
        state, why = _status(lc, srec["file"])
        return state, f"series {srec.get('name', '')} ({code}): {why}"
    if not rec or not rec.get("lifecycle"):
        if _generic(line):
            return "warning", "generic part chosen by value: libs keeps no part record, so no lifecycle is recorded"
        return "fail", "no part record with a lifecycle in libs (kicad/generator parts/, bga/ or records/, PLIB-003)"
    return _status(rec["lifecycle"], rec["file"])


def _status(lc, file):
    status = str(lc.get("status", ""))
    where = f"{status}; {lc.get('source', '')}{', read ' + lc['read'] if lc.get('read') else ''} ({file})"
    low = status.lower()
    if any(w in low for w in ENDING):
        return "fail", where
    if low.strip(" .") in ACTIVE:
        return "pass", where
    if low in ("not stated", "not read"):
        return "unverified", where + ": the manufacturer states no status"
    return "unverified", where + ": status not recognised"


def datasheet(line, libs, cache=None):
    files = []
    if line["mpn"]:
        # the manifest names the base MPN; a BOM that names the ordered code reaches it through the part record
        for code in (line["mpn"], getattr(libs, "base", {}).get(key(line["mpn"]), "")):
            files = files or [f for f in libs.manifest.get(key(code), []) if f.get("kind") == "datasheet"]
    series = None if files else libs.series_of(line)
    if series and series[1].get("datasheet") in libs.files:
        files = [libs.files[series[1]["datasheet"]]]
    if not files:
        urls = sorted({p["datasheet"] for p in line["parts"] if p["datasheet"].startswith("http")})
        if urls:
            return "warning", f"not in the part record (parts/manifest.toml); the Datasheet field gives {urls[0]}"
        return "fail", "no datasheet: not in the part record and no Datasheet field"
    hashed = [f for f in files if f.get("sha256")]
    if not hashed:
        return "warning", f"{files[0]['id']}: no sha256, so the cached copy cannot be verified"
    f = hashed[0]
    what = f"{f['id']} ({f.get('revision', 'no revision')})"
    if cache is None:
        return "pass", what + ", sha256 recorded"
    got = cache(f)
    if got == "cached":
        return "pass", what + ", cached and verified"
    return "warning", what + f": the local cache has it {got} (odw parts sync --mpn {line['mpn']})"


def land(line, libs, checks):
    """The land's source: libs generator data, or a land check of the board (`--lands`)."""
    if line["lib_in_libs"]:
        info = libs.lands.get(line["fp"])
        if not info:
            return "fail", f"{line['fpid']}: a libs footprint with no generator data"
        where = f"{info['kind']}: {info['cite']} ({info['file']})"
        if info["unverified"]:
            at, text = info["unverified"][0]
            more = f" (and {len(info['unverified']) - 1} more)" if len(info["unverified"]) > 1 else ""
            return "unverified", f"{where}; UNVERIFIED in {at}: {text}{more}"
        if info["kind"] == "ipc7351b":
            return "warning", where + "; derived by IPC-7351B from the package drawing, not the maker's own land"
        return "pass", where
    for c in checks:
        if c["footprint"] in (line["fpid"], line["fp"]) and (not c.get("mpns") or any(fnmatch.fnmatchcase(line["mpn"], m) for m in c["mpns"])):
            status = c.get("status")
            if status == "verified":
                return "pass", f"checked: {c['source']}"
            if status == "deviates":
                return "warning", f"{c['source']}: {c.get('reason', 'differs from the drawing')}"
            return "unverified", f"{c.get('source', 'no source')}: {c.get('reason', 'not checked')}"
    return "unverified", f"{line['fpid']}: not generated from a cited land and no land check recorded"


def model(line, resolve):
    missing, none = [], []
    for p in line["parts"]:
        if not p["models"]:
            none.append(p["ref"])
            continue
        for m in p["models"]:
            path = resolve(m)
            if path is None:
                return "unverified", f"{m}: a path variable is not set"
            if not os.path.isfile(path):
                missing.append(f"{p['ref']} {m}")
    if none:
        return "fail", f"no 3D model: {', '.join(none)}"
    if missing:
        return "fail", f"model file not found: {missing[0]}" + (f" and {len(missing) - 1} more" if len(missing) > 1 else "")
    return "pass", line["parts"][0]["models"][0]


def _rotate(dx, dy, deg):
    """(dx, dy) turned by `deg` counter-clockwise as seen from the top (+y down)."""
    for _ in range(int(deg) // 90 % 4):
        dx, dy = dy, -dx
    return dx, dy


def zero_orientation(geo, eps=1e-3):
    """The turn (0, 90, 180, 270, counter-clockwise) that brings the footprint to the zero orientation the CPL
    convention assumes: pin 1 at the left for a two-terminal part, at the top left (or top centre) otherwise; None if
    no turn gets there, as when pin 1 is at
    the centre; 'none' if there is no pin 1."""
    pads = [p for p in geo["pads"] if p["type"] != "np_thru_hole" and p["number"]]
    p1 = next((p for p in pads if p["number"] in ("1", "A1")), None)
    if not p1:
        return "none", None
    b = geo["body"]
    dx, dy = p1["x"] - (b[0] + b[2]) / 2, p1["y"] - (b[1] + b[3]) / 2
    two = len({p["number"] for p in pads}) == 2
    for r in (0, 90, 180, 270):
        x, y = _rotate(dx, dy, r)
        if (x < -eps and abs(y) < abs(x)) if two else (x < -eps and y <= eps or abs(x) <= eps and y < -eps):
            return r, (round(dx, 3), round(dy, 3))
    return None, (round(dx, 3), round(dy, 3))


def cpl(line, geometry):
    geo = geometry(line)
    if geo is None:
        return "unverified", f"{line['fpid']}: library footprint not found"
    if not geo["pads"]:
        return "n/a", "no pads"
    b = geo["body"]
    off = math.hypot((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
    turn, at = zero_orientation(geo)
    notes, state = [], "pass"
    if off > ORIGIN_TOL:
        state = "warning"
        notes.append(f"anchor {off:.3f} mm from the body centre ({geo['body_from']} box), so the CPL point is not the part centre")
    if turn == "none":
        notes.append("no pin 1 pad: orientation from the drawing")
    elif turn is None:
        state = "unverified"
        notes.append(f"pin 1 at {at}: no zero orientation found")
    elif turn:
        state = "warning"
        notes.append(f"pin 1 at {at} from the body centre: {turn}° off the zero orientation (pin 1 "
                     f"{'left' if len({p['number'] for p in geo['pads']}) == 2 else 'top left'}), so the assembler corrects the rotation")
    return state, "; ".join(notes) if notes else "anchor at the body centre, pin 1 in the zero orientation"
