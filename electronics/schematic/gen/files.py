"""The project files KiCad reads besides the sheets: the .kicad_pro (ERC severities, net classes, bus
aliases, text variables) and the symbol and footprint library tables."""

from __future__ import annotations

import json
import os
import tomllib

from . import config, library

ERC_ERRORS = ["endpoint_off_grid", "four_way_junction", "pin_not_connected", "label_dangling",
              "hier_label_mismatch", "power_pin_not_driven", "unresolved_variable", "unannotated",
              "duplicate_reference", "missing_power_pin", "multiple_net_names", "similar_labels",
              "similar_power", "similar_label_and_power", "same_local_global_label",
              "same_local_global_power", "no_connect_connected", "no_connect_dangling",
              "wire_dangling", "unconnected_wire_endpoint", "pin_not_driven", "undefined_netclass",
              "ground_pin_not_ground"]
ERC_OTHERS = {"lib_symbol_issues": "warning", "lib_symbol_mismatch": "warning", "footprint_link_issues": "warning",
              "footprint_filter": "ignore", "single_global_label": "warning", "isolated_pin_label": "warning",
              "missing_input_pin": "warning", "missing_bidi_pin": "warning", "missing_unit": "warning",
              "net_not_bus_member": "warning", "pin_to_pin": "warning", "simulation_model_issue": "ignore",
              "bus_definition_conflict": "error", "bus_entry_needed": "error", "bus_to_bus_conflict": "error",
              "bus_to_net_conflict": "error", "different_unit_footprint": "error", "different_unit_net": "error",
              "duplicate_sheet_names": "error", "extra_units": "error", "label_multiple_wires": "warning",
              "unit_value_mismatch": "error", "stacked_pin_name": "warning", "field_name_whitespace": "warning"}
# the field names the craft standard uses (libs kicad/ craft standard); Spec is the one shown
FIELDS = ("Manufacturer", "MPN", "Spec", "Block", "Constraints", "Manufacturer_2", "MPN_2", "Alternate",
          "Second_Source", "Checked")
DEFAULT_CLASS = {"name": "Default", "priority": 2147483647, "wire_width": 6, "bus_width": 12, "clearance": 0.2,
                 "track_width": 0.2, "via_diameter": 0.6, "via_drill": 0.3, "microvia_diameter": 0.3,
                 "microvia_drill": 0.1, "diff_pair_width": 0.2, "diff_pair_gap": 0.25, "diff_pair_via_gap": 0.25,
                 "line_style": 0, "pcb_color": "rgba(0, 0, 0, 0.000)", "schematic_color": "rgba(0, 0, 0, 0.000)"}


def netclasses(toml_path, extra_patterns):
    """Project net classes from a net-class file (`[[class]]` with name, optional patterns,
    width_outer_um, differential_ohm, gap_outer_um), and their assignment patterns: each class's
    `patterns` there, then `extra_patterns` (class name to patterns, derived from the sheets)."""
    with open(toml_path, "rb") as fh:
        data = tomllib.load(fh)
    patterns = {c["name"]: c["patterns"] for c in data.get("class", []) if c.get("patterns")}
    for cls, plist in extra_patterns.items():
        patterns.setdefault(cls, []).extend(plist)
    classes = []
    for i, c in enumerate(data.get("class", [])):
        k = {"name": c["name"], "priority": i, "schematic_color": "rgba(0, 0, 0, 0.000)",
             "pcb_color": "rgba(0, 0, 0, 0.000)"}
        if "width_outer_um" in c:
            w = c["width_outer_um"] / 1000.0
            if "differential_ohm" in c:
                k["diff_pair_width"] = w
                k["diff_pair_gap"] = c.get("gap_outer_um", 100.0) / 1000.0
            k["track_width"] = w
        classes.append(k)
    names = {c["name"] for c in classes}
    pats = []
    for cls, plist in patterns.items():
        if cls not in names:
            raise SystemExit(f"schematic generator: pattern class {cls} is not in {toml_path}")
        for p in plist:
            pats.append({"netclass": cls, "pattern": p})
    return classes, pats


def project_file(classes, patterns, wks, aliases=None, text_variables=None, board_severities=None):
    """The .kicad_pro: ERC severities, the drawing sheet `wks`, net classes and patterns, bus aliases,
    the text variables (in their order) and the board's DRC rule severities."""
    sev = {k: "error" for k in ERC_ERRORS}
    sev.update(ERC_OTHERS)
    pro = {
        "meta": {"filename": config.get().project + ".kicad_pro", "version": 3},
        "erc": {"erc_exclusions": [], "meta": {"version": 0}, "rule_severities": sev},
        "schematic": {
            "page_layout_descr_file": wks,
            "connection_grid_size": 50.0,
            "annotate_start_num": 0,
            # unit notation ".A": a unit reads "U3501.System", not "U3501System" (libs kicad/ craft standard §9.4)
            "subpart_id_separator": 46,
            "subpart_first_id": 65,
            "drawing": {"default_text_size": 50.0, "default_line_thickness": 6.0, "default_wire_thickness": 6.0,
                        "default_bus_thickness": 12.0, "default_junction_size": 40.0, "junction_size_choice": 3,
                        "label_size_ratio": 0.3, "pin_symbol_size": 25.0, "text_offset_ratio": 0.3,
                        "intersheets_ref_show": True, "intersheets_ref_short": False,
                        "intersheets_ref_prefix": "[", "intersheets_ref_suffix": "]",
                        "intersheets_ref_own_page": False,
                        "field_names": [{"name": f, "url": False, "visible": f == "Spec"} for f in FIELDS]},
            "meta": {"version": 1},
            "bus_aliases": {k: list(v) for k, v in (aliases or {}).items()},
        },
        "board": {"design_settings": {"rule_severities": dict(board_severities or {})}},
        "net_settings": {"classes": [DEFAULT_CLASS] + classes, "meta": {"version": 4}, "netclass_assignments": None,
                         "netclass_patterns": patterns},
        "text_variables": dict(text_variables or {}),
        "sheets": [],
        "libraries": {"pinned_footprint_libs": [], "pinned_symbol_libs": []},
    }
    return json.dumps(pro, indent=2) + "\n"


def sym_table():
    """sym-lib-table: every library of library.LIBS, in its order."""
    rows = []
    for nick, (_path, kind) in library.LIBS.items():
        if kind == "opendap":
            uri, descr = f"${{ODAP_LIBS_DIR}}/kicad/symbols/{nick}.kicad_sym", "libs kicad/"
        elif kind == "local":
            uri, descr = f"${{KIPRJMOD}}/../lib/symbols/{nick}.kicad_sym", "Project-only symbols, written by generator/"
        else:
            uri, descr = f"${{KICAD10_SYMBOL_DIR}}/{nick}.kicad_sym", "KiCad stock library"
        rows.append(f'  (lib (name "{nick}")(type "KiCad")(uri "{uri}")(options "")(descr "{descr}"))')
    return "(sym_lib_table\n  (version 7)\n" + "\n".join(rows) + "\n)\n"


def fp_table():
    """fp-lib-table: every footprint library of libs kicad/ (so a part added there needs no edit), the
    project's, then KiCad's stock libraries the parts use."""
    libs = config.get().libraries
    opendap = sorted(n[:-len(".pretty")] for n in os.listdir(os.path.join(libs.kicad_dir, "footprints"))
                     if n.endswith(".pretty"))
    rows = [f'  (lib (name "{n}")(type "KiCad")(uri "${{ODAP_LIBS_DIR}}/kicad/footprints/{n}.pretty")(options "")(descr "libs kicad/"))'
            for n in opendap]
    rows.append(f'  (lib (name "{libs.local}")(type "KiCad")(uri "${{KIPRJMOD}}/../lib/footprints/{libs.local}.pretty")'
                '(options "")(descr "Project-only footprints, written by generator/"))')
    rows += [f'  (lib (name "{n}")(type "KiCad")(uri "${{KICAD10_FOOTPRINT_DIR}}/{n}.pretty")(options "")(descr "KiCad stock library"))'
             for n in libs.fp_stock]
    return "(fp_lib_table\n  (version 7)\n" + "\n".join(rows) + "\n)\n"
