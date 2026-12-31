"""A KiCad project's Board Setup minimums at its fab rules' floor.

KiCad checks the Board Setup minimums (the project's board.design_settings.rules) on every item, whatever the
custom rules say. Each minimum here is the lowest value the fab rules give that constraint in any of their rules:
the first source of a composed .kicad_dru (compose.py writes a "# Source:" line before each source's block). So
KiCad's global check equals the fab floor: never below it, and never above a value a craft or product rule allows.
A minimum the fab rules do not set stays 0 (no global check): a craft or product rule that sets a constraint only
for some items (silk to pads, say) is no floor for every item. Microvia and other drills and diameters are told
apart by the rule's condition (Via_Type == 'Micro').

compose.py writes them into <project>.kicad_pro and checks them when the manifest says board_setup = true.
Standard library only.
"""
import json
import re

UNIT = {"mm": 1.0, "mil": 0.0254}
MICRO = "Via_Type == 'Micro'"
# Board Setup minimum -> (DRU constraint, which vias: "micro", "other" or None for every item)
SETUP = {
    "min_clearance": ("clearance", None),
    "min_connection": ("connection_width", None),
    "min_copper_edge_clearance": ("edge_clearance", None),
    "min_hole_clearance": ("hole_clearance", None),
    "min_hole_to_hole": ("hole_to_hole", None),
    "min_microvia_diameter": ("via_diameter", "micro"),
    "min_microvia_drill": ("hole_size", "micro"),
    "min_silk_clearance": ("silk_clearance", None),
    "min_text_height": ("text_height", None),
    "min_text_thickness": ("text_thickness", None),
    "min_through_hole_diameter": ("hole_size", "other"),
    "min_track_width": ("track_width", None),
    "min_via_annular_width": ("annular_width", None),
    "min_via_diameter": ("via_diameter", "other"),
}


def floors(dru_text):
    """{(constraint, vias): lowest min} over every rule of a .kicad_dru text."""
    out = {}
    for body in re.findall(r'\(rule "[^"]+"(.*?)\n\)', dru_text, re.S):
        cond = re.search(r'\(condition "(.*?)"\)\s*\n', body, re.S)
        micro = bool(cond and MICRO in cond.group(1))
        for name, value, unit in re.findall(r"\(constraint (\w+) \(min ([\d.]+)(mm|mil)\)", body):
            v = round(float(value) * UNIT[unit], 4)
            for key in ((name, None), (name, "micro" if micro else "other")):
                out[key] = min(out.get(key, v), v)
    return out


def fab_rules(dru_text):
    """The first source's block of a composed .kicad_dru; the whole text when it names no source."""
    parts = re.split(r"^# Source: .*$", dru_text, flags=re.M)
    return parts[1] if len(parts) > 1 else dru_text


def minimums(dru_text):
    """{Board Setup key: mm} for a composed .kicad_dru text."""
    f = floors(fab_rules(dru_text))
    return {k: f.get(c, 0.0) for k, c in SETUP.items()}


def stale(pro, dru_text):
    """{key: (the project's value, the floor)} for every minimum of the project (parsed .kicad_pro) off the floor."""
    rules = pro.get("board", {}).get("design_settings", {}).get("rules", {})
    return {k: (rules.get(k), v) for k, v in minimums(dru_text).items() if rules.get(k) != v}


def applied(pro_text, dru_text):
    """The .kicad_pro text with its minimums at the floor (KiCad's layout: two-space JSON and a final newline);
    the text unchanged when none is off the floor."""
    pro = json.loads(pro_text)
    if not stale(pro, dru_text):
        return pro_text
    if not isinstance(pro.get("board", {}).get("design_settings"), dict):
        raise ValueError("the project file has no board.design_settings")
    pro["board"]["design_settings"].setdefault("rules", {}).update(minimums(dru_text))
    return json.dumps(pro, indent=2, ensure_ascii=False) + "\n"
