"""Prototype assembly checks of one BOM line against an assembly house's published capabilities (`--house`) and the
parts' assembly facts from their datasheets (`--facts`): can a standard prototype assembly line place and solder it?

Each check returns (state, reason) for the evaluation matrix (core odw.evaluate): pass, warning (the conditional
case: placeable with a special process, or a fact the house has to confirm), fail, unverified (a fact missing).
Every rule and its source is in docs/specs/assembly-readiness.md §6.
"""
import fnmatch
import math
import re

from libsidx import key

HOUSE_SCHEMA = "opendap.assembly-house/v1"
FACTS_SCHEMA = "opendap.assembly-facts/v1"
PROCESSES = ("reflow", "pin-in-paste", "tht", "press-fit", "hand", "mechanical")
PACKAGING = ("reel", "cut-tape", "tray", "tube", "bulk")
BGA_NAME = re.compile(r"BGA", re.I)


def facts_for(line, facts):
    """The facts entry of the line's MPN: an exact MPN first, else the longest matching shell pattern."""
    m = key(line["mpn"]) if line["mpn"] else None
    if not m:
        return None
    best, size = None, -1
    for f in facts:
        for pat in f.get("mpns", []):
            k = key(pat)
            if k == m:
                return f
            if any(c in pat for c in "*?[") and fnmatch.fnmatchcase(m, k) and len(k) > size:
                best, size = f, len(k)
    return best


def _cite(f):
    return f" ({f['source']})" if f and f.get("source") else ""


def _unverified(f, field):
    return bool(f) and field in f.get("unverified", [])


def _pitch(pads):
    """The smallest centre distance between two numbered pads of different numbers, or None for fewer than two."""
    best = None
    pads = [p for p in pads if p["number"]]
    for i, a in enumerate(pads):
        for b in pads[i + 1:]:
            if a["number"] == b["number"]:
                continue
            d = math.hypot(a["x"] - b["x"], a["y"] - b["y"])
            if d > 0 and (best is None or d < best):
                best = d
    return best


def _kind(line, geo, smd):
    if BGA_NAME.search(line["fp"]):
        return "bga"
    if len({p["number"] for p in smd}) == 2 and line["fp"].startswith(("R_", "C_", "L_", "D_", "LED_", "Fuse_")):
        return "chip"
    return "leaded"


def _side_limits(house, substrate):
    return house.get(substrate, {}) if substrate != "rigid" else {}


def placeable(line, geo, house, substrate="rigid"):
    """Machine placement at the house: process from the footprint's pads, pitch and chip size against the house."""
    if geo is None:
        return "unverified", "footprint not found: its pads cannot be read"
    pads = geo["pads"]
    smd = [p for p in pads if p["type"] == "smd" and p["number"]]
    nums = {p["number"] for p in smd}
    # A plated hole numbered as an SMD pad is a via in that pad (thermal vias in an exposed pad), not a lead.
    tht = [p for p in pads if p["type"] == "thru_hole" and p["number"] and p["number"] not in nums]
    name, procs = house["name"], house.get("processes", [])
    notes, state = [], "pass"
    if tht:
        if "tht" not in procs:
            return "fail", f"{len(tht)} plated through-hole pad(s): {name} publishes no through-hole assembly"
        state = "warning"
        notes.append(f"{len(tht)} plated through-hole pad(s): through-hole assembly, not the reflow line "
                     f"({name}: {house.get('tht_cite', 'THT offered')})")
    if not smd and not tht:
        return "n/a", "no solderable pads (a mechanical or board-only footprint)"
    kind = _kind(line, geo, smd)
    flex = _side_limits(house, substrate)
    pitch = _pitch(smd)
    if kind == "bga":
        lim = flex.get("bga_pitch_min_mm", house["bga_pitch_min_mm"])
        if pitch is None or pitch + 1e-9 < lim:
            return "fail", f"BGA pitch {pitch:.2f} mm below {name}'s {lim} mm ({substrate})"
        cite = flex.get("cite", "") if "bga_pitch_min_mm" in flex else house.get("bga_cite", "")
        notes.append(f"BGA pitch {pitch:.2f} mm ≥ {lim} mm ({substrate}; {cite}); X-ray inspection")
    elif kind == "chip":
        b = geo["body"]
        size = sorted([abs(b[2] - b[0]), abs(b[3] - b[1])])
        lim = sorted(house["chip_min_mm"])
        if size[1] + 1e-9 < lim[1] or size[0] + 1e-9 < lim[0]:
            return "fail", f"chip body {size[1]:.2f} × {size[0]:.2f} mm smaller than {name}'s smallest ({house.get('chip_cite', '')})"
        notes.append(f"chip {size[1]:.2f} × {size[0]:.2f} mm ≥ {lim[1]} × {lim[0]} mm ({house.get('chip_cite', '')})")
    elif pitch is not None:
        lim = house["fine_pitch_min_mm"]
        if pitch + 1e-9 < lim:
            return "fail", f"pad pitch {pitch:.2f} mm below {name}'s {lim} mm fine pitch"
        notes.append(f"smallest pad pitch {pitch:.2f} mm ≥ {lim} mm ({house.get('fine_pitch_cite', '')})")
    if flex.get("published") is False:
        state = "warning"
        notes.append(f"{substrate} assembly limits not published by {name} ({flex.get('cite', 'ask')})")
    return state, "; ".join(notes)


def process(line, f, house):
    """The soldering process the part needs, from its facts (else the footprint: reflow for SMD)."""
    name = house["name"]
    proc = (f or {}).get("process")
    if proc is None:
        return "unverified", "no process in the part's assembly facts"
    if proc not in PROCESSES:
        return "unverified", f"process {proc!r} not one of {', '.join(PROCESSES)}"
    if proc in ("reflow", "pin-in-paste"):
        return "pass", f"{proc}{_cite(f)}"
    if proc == "mechanical":
        return "n/a", f"not soldered: fitted at box build{_cite(f)}"
    if proc == "hand":
        return "fail", f"needs hand soldering{_cite(f)}: below the floor (machine assembly at prototype scale)"
    offered = proc.replace("-", "") in [p.replace("-", "") for p in house.get("processes", [])]
    if not offered:
        return "fail", f"needs {proc}{_cite(f)}: {name} publishes no {proc}"
    return "warning", f"needs {proc}{_cite(f)}: a special process at {name}, quoted separately"


def packaging(line, f, house):
    pk = (f or {}).get("packaging")
    if not pk:
        return "unverified", "no packaging in the part's assembly facts (the datasheet's packing section)"
    pk = [pk] if isinstance(pk, str) else list(pk)
    bad = [p for p in pk if p not in PACKAGING]
    if bad:
        return "unverified", f"packaging {', '.join(bad)} not one of {', '.join(PACKAGING)}"
    feed = [p for p in pk if p in house.get("feeders", [])]
    if _unverified(f, "packaging"):
        return "unverified", f"packaging {', '.join(pk)} marked UNVERIFIED{_cite(f)}"
    if feed:
        return "pass", f"{', '.join(pk)}{_cite(f)}; {house['name']} feeds {', '.join(feed)}"
    if any(p in house.get("accepts", []) for p in pk):
        return "warning", f"{', '.join(pk)}{_cite(f)}: accepted by {house['name']} but not fed by machine (tray or hand)"
    return "fail", f"{', '.join(pk)}{_cite(f)}: {house['name']} accepts {', '.join(house.get('accepts', []))}"


def msl(line, f, house):
    v = (f or {}).get("msl")
    if v is None:
        return "unverified", "no moisture sensitivity level in the part's assembly facts"
    if str(v).lower() in ("n/a", "none", "not applicable"):
        return "pass", f"not moisture sensitive{_cite(f)}"
    lvl = str(v).lower()
    order = ["1", "2", "2a", "3", "4", "5", "5a", "6"]
    if lvl not in order:
        return "unverified", f"MSL {v!r} not a J-STD-020 level"
    ok = str(house.get("msl_handled_max", "3")).lower()
    if _unverified(f, "msl"):
        return "unverified", f"MSL {v} marked UNVERIFIED{_cite(f)}"
    if order.index(lvl) <= order.index(ok):
        return "pass", f"MSL {v}{_cite(f)} ≤ {ok} ({house.get('msl_cite', '')})"
    return "warning", f"MSL {v}{_cite(f)} above {ok}: dry pack and bake to the label, for the house to confirm"


def reflow(line, f, house, passes=None):
    """The part's maximum reflow peak against the lowest peak the house's lead-free profile can run (the solder paste's
    minimum), and its rated cycles against the passes the board needs (one per side that carries parts). The board's
    profile must also stay at or below every part's maximum: profile_window() gives that window."""
    if (f or {}).get("process") in ("mechanical", "tht", "hand", "press-fit"):
        return "n/a", f"not reflowed ({f['process']})"
    peak = (f or {}).get("reflow_peak_c")
    if peak is None:
        return "unverified", "no peak reflow temperature in the part's assembly facts"
    need = house["reflow_peak_min_c"]
    passes = passes or house.get("reflow_passes", 2)
    cyc = f.get("reflow_cycles")
    if _unverified(f, "reflow_peak_c"):
        return "unverified", f"peak {peak} °C marked UNVERIFIED{_cite(f)}"
    if peak < need:
        return "fail", f"maximum peak {peak} °C{_cite(f)} below the {need} °C a lead-free profile needs ({house.get('reflow_cite', '')})"
    if cyc is not None and cyc < passes:
        return "fail", f"rated for {cyc} reflow cycle(s){_cite(f)}; the board takes {passes}"
    tail = f"; {cyc} cycles" if cyc is not None else "; cycles not stated"
    state = "pass" if cyc is not None else "warning"
    return state, f"maximum peak {peak} °C ≥ {need} °C{tail}{_cite(f)}"


def profile_window(lines, facts, house):
    """The board's reflow peak window: from the house's lowest lead-free peak up to the lowest maximum peak of the
    parts it reflows, and the line that sets that ceiling. None when no part states a maximum."""
    ceiling = None
    for line in lines:
        f = facts_for(line, facts)
        if not f or f.get("process") not in (None, "reflow", "pin-in-paste") or f.get("reflow_peak_c") is None:
            continue
        if "reflow_peak_c" in f.get("unverified", []):
            continue
        if ceiling is None or f["reflow_peak_c"] < ceiling[0]:
            ceiling = (f["reflow_peak_c"], line)
    if ceiling is None:
        return None
    low = house["reflow_peak_min_c"]
    return {"min_c": low, "max_c": ceiling[0], "set_by": ceiling[1]["mpn"], "open": ceiling[0] >= low}


def pad_area(geo):
    """Solderable pad area of a footprint, mm²: rectangles as w × h, circles and ovals as their ellipse."""
    a = 0.0
    for p in geo["pads"]:
        if p["type"] not in ("smd", "thru_hole") or not p["number"]:
            continue
        a += (math.pi / 4 if p.get("shape") in ("circle", "oval") else 1.0) * p["w"] * p["h"]
    return a


# The densest material taken for a part with no published mass: copper, 8.96 g/cm3 (CRC Handbook, near room
# temperature, as compiled in "Densities of the elements (data page)"; the Copper Development Association gives 8.92
# at 20 degrees C). A plastic package, a ceramic or ferrite chip and their leads are lighter per volume; a part with a
# denser body (a tungsten or gold slug, a tantalum capacitor) needs its own mass in the facts.
DENSITY_MAX_G_CM3 = 8.96


def mass_bound(line, envelopes, hanging, density=DENSITY_MAX_G_CM3, geo=None):
    """The heaviest hanging part's envelope (plan box x height, mm) times the density ceiling, g; None when a hanging
    part has no envelope. The plan box is the footprint's body drawing (F.Fab) joined with its pads (the leads lie over
    them) when the footprint has one, else the envelope's box, else (an envelope with a height only, from the 3D
    model) the courtyard joined with the pads; the height is the envelope's."""
    side = {"F": "front", "B": "back"}[hanging]
    plan = joined = None
    if geo and geo.get("pad_box"):
        b, q = geo["body"], geo["pad_box"]
        joined = (max(b[2], q[2]) - min(b[0], q[0]), max(b[3], q[3]) - min(b[1], q[1]))
        if geo.get("body_from") == "F.Fab":
            plan = joined
    best = None
    for p in line["parts"]:
        if p["side"] != hanging:
            continue
        e = (envelopes or {}).get(p["ref"])
        if not e or e.get("side", side) != side:
            return None
        if plan or e.get("box") is None:
            if not (plan or joined):
                return None
            dx, dy = plan or joined
        else:
            x0, y0, x1, y1 = e["box"]
            dx, dy = x1 - x0, y1 - y0
        dims = (dx, dy, e["height"])
        g = dims[0] * dims[1] * dims[2] * density / 1000.0
        if best is None or g > best[0]:
            best = (g, p["ref"], dims)
    return best


def second_side(line, geo, f, house, hanging="B", board_sides=("F", "B"), envelopes=None,
                density=DENSITY_MAX_G_CM3):
    """Parts on the side reflowed first hang under the board in the second pass: mass over pad area. With no
    published mass, the part's envelope times the density ceiling bounds it (mass_bound), unless its facts set
    no_mass_bound, the reason the bound does not describe it (a cavity package)."""
    if len(set(board_sides)) < 2:
        return "n/a", "single-sided board: one reflow pass, nothing hangs"
    sides = sorted({p["side"] for p in line["parts"]})
    if hanging not in sides:
        return "n/a", f"not on the hanging side ({hanging})"
    lim = house["second_side"]["max_mg_per_mm2"]
    mass = (f or {}).get("mass_g")
    if geo is None:
        return "unverified", "footprint not found: no pad area"
    area = pad_area(geo)
    if mass is None or _unverified(f, "mass_g"):
        skip = (f or {}).get("no_mass_bound")
        b = mass_bound(line, envelopes, hanging, density, geo) if envelopes and not skip else None
        if b and area > 0:
            g, ref, (dx, dy, dz) = b
            r = g * 1000 / area
            rule = house["second_side"].get("cite", "")
            how = (f"bound {g * 1000:.1f} mg ({ref} envelope {dx:.2f} x {dy:.2f} x {dz:.2f} mm x {density} g/cm³) "
                   f"on {area:.2f} mm² = {r:.1f} mg/mm²")
            if r <= lim:
                return "pass", f"{how} ≤ {lim} ({rule}); no published mass needed"
            return "warning", f"{how} > {lim} ({rule}): the bound is over the limit: the real mass, glue or a carrier"
    if mass is None:
        if _unverified(f, "mass_g"):
            na = f"; bound not applicable ({f['no_mass_bound']})" if f.get("no_mass_bound") else ""
            return "unverified", f"on side {hanging}; mass not published{_cite(f)}{na} (pad area {area:.2f} mm²)"
        return "unverified", f"on side {hanging}; no mass in the part's assembly facts (pad area {area:.2f} mm²)"
    if area <= 0:
        return "unverified", f"on side {hanging}; no solderable pad area"
    r = mass * 1000 / area
    rule = house["second_side"].get("cite", "")
    if _unverified(f, "mass_g"):
        return "unverified", f"mass {mass} g marked UNVERIFIED{_cite(f)}"
    if r <= lim:
        return "pass", f"{mass * 1000:.1f} mg on {area:.2f} mm² = {r:.1f} mg/mm² ≤ {lim} ({rule})"
    return "warning", (f"{mass * 1000:.1f} mg on {area:.2f} mm² = {r:.1f} mg/mm² > {lim} ({rule}): glue, a carrier, "
                       f"or move it to the side reflowed last")
