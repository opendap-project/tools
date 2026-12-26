#!/usr/bin/env python3
"""Check a KiCad board against the parts of the OpenDAP PCB craft standard that DRC cannot check.

Usage:
    pcb-craft-check.py [--json] [--config FILE] [--target Qn] [--no-drc] BOARD.kicad_pcb

Run it with KiCad's bundled Python (it needs pcbnew); `odw craft check` finds that Python.
Keep it compatible with Python 3.9, the version KiCad 10 ships on macOS.

The standard is libs' kicad/docs/specs/pcb-craft-standard.md
(https://github.com/opendap-project/libs/blob/main/kicad/docs/specs/pcb-craft-standard.md). Each
check carries its CRAFT ID and its quality level (RFC 0010, Q0 to Q4). Unless --no-drc, the board's
DRC (kicad-cli, with its own <project>.kicad_dru) is folded in: a rule whose name carries "[Qn]"
counts at that level; any other DRC error and every unconnected item count at Q0 (the fab and
electrical rules); other DRC warnings are listed but gate nothing.

The report groups results by level and prints the level the board reaches: the highest level at
which every item at or below it passes. Items above the target are debt, not failures.

Configuration, optional, next to the board as <project>.craft.toml (or --config):

    version = 1
    target = "Q1"                 # the level this build targets (default Q1)
    oshwa_uid = "XX000000"        # only once OSHWA has certified the board (CRAFT-23)
    process = "flex"              # rigid (default), flex or rigid-flex: the flex checks of §14 (flexcheck.py)

    [[symmetry]]                  # CRAFT-34, one table per mirrored pair of blocks
    name = "Headphone amplifier L/R"
    a = ["R1??", "C1??", "U1??"]  # references of block A (fnmatch patterns), or "group:NAME"
    offset = 100                  # block B reference = block A reference number + offset
    axis = "vertical"             # vertical (mirror about x = c), horizontal (about y = c),
                                  # or none (B is A translated)
    tolerance = 0.05              # mm (default 0.05)

Footprint exemptions: a footprint field Craft_Exempt = "CRAFT-30 CRAFT-31: reason" exempts that
footprint from the named checks. Exemptions are listed in the report.

Exit status: 0 every item at or below the target passes, 1 otherwise, 2 usage error.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # this check's models and report
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "craft"))  # craftrules
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "core", "kicad"))  # core/kicad: the S-expression model (HL-71)
import craftrules  # noqa: E402  (tools/craft: the rules as data, tools/craft/rules.toml)
import docscheck  # noqa: E402  (the documentation layers: CRAFT-60 to CRAFT-62, CRAFT-71)
import flexcheck  # noqa: E402  (the flex checks, §14, when the configuration's process is not rigid)
import pcbmodel  # noqa: E402  (tools/craft: the board model and its helpers)
import pcbreport  # noqa: E402  (tools/craft: the DRC fold, the configuration and the report)
import checks_copper  # noqa: E402  (the copper checks: tracks, vias, drills, zones)
import checks_mech  # noqa: E402  (the placement and mechanical checks)
import checks_silk  # noqa: E402  (the silk, fabrication-layer and marking checks)

RULES = craftrules.load()
LEVELS = RULES.levels
GRID = RULES.limit("CRAFT-30", "placement_grid_mm")
TEXT_SET = tuple(tuple(p) for p in RULES.limit("CRAFT-02", "text_set_mm"))
SILK_EDGE = RULES.limit("CRAFT-08", "silk_to_edge_mm")
REF_NEAR = RULES.limit("CRAFT-12", "reference_to_courtyard_max_mm")
MAX_DRILLS = RULES.limit("CRAFT-46", "drill_sizes_max")
ZONE_MIN_WIDTH = RULES.limit("CRAFT-50", "zone_min_width_mm")
PASSIVES = ("R", "C", "L", "FB")
POLARISED = ("U", "IC", "D", "LED", "Q", "J", "P", "BT", "Y")
MOUNTING = ("H", "MH")
# Impedance-controlled net classes, named <name>_<ohms>D or <name>_<ohms>SE (as the T1 board's
# USB3_90D and PCIE_85D): the same patterns exempt them in the craft DRC rules.
IMPEDANCE = ("*_??D", "*_???D", "*_??SE", "*_???SE")
HOLDER = RULES.limit("CRAFT-21", "holder")
LICENCES = tuple(RULES.limit("CRAFT-21", "licences"))
SPEC = RULES.spec
pcbnew = None  # KiCad's module, set by main() once a board is checked
FAMILIES = (checks_silk, checks_mech, checks_copper)
for _m in (pcbmodel, pcbreport) + FAMILIES:
    _m.bind(globals())
from pcbmodel import Board, Quiet  # noqa: E402
from pcbreport import fold_drc, load_config, order, render  # noqa: E402

# The checks live in their families (checks_silk, checks_mech, checks_copper; docscheck and flexcheck), the board
# model in pcbmodel and the DRC fold and report in pcbreport; main() runs them in the report's order.


def main(argv):
    args = list(argv)
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if args else 2
    as_json = "--json" in args
    no_drc = "--no-drc" in args
    cfg_path, target = None, None
    rest = []
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("--json", "--no-drc"):
            pass
        elif a in ("--config", "--target"):
            if i + 1 >= len(args):
                print(f"pcb-craft-check: {a} needs a value", file=sys.stderr)
                return 2
            if a == "--config":
                cfg_path = args[i + 1]
            else:
                target = args[i + 1]
            i += 1
        elif a.startswith("-"):
            print(f"pcb-craft-check: unknown option {a}", file=sys.stderr)
            return 2
        else:
            rest.append(a)
        i += 1
    if len(rest) != 1 or not rest[0].endswith(".kicad_pcb"):
        print("usage: pcb-craft-check.py [--json] [--config FILE] [--target Qn] [--no-drc] BOARD.kicad_pcb",
              file=sys.stderr)
        return 2
    path = os.path.abspath(rest[0])
    if not os.path.exists(path):
        print(f"pcb-craft-check: {path} not found", file=sys.stderr)
        return 2
    global pcbnew
    pcbmodel.load_pcbnew()
    pcbnew = pcbmodel.pcbnew
    for m in FAMILIES:
        m.use(pcbnew)
    cfg_path = cfg_path or path[: -len(".kicad_pcb")] + ".craft.toml"
    cfg = load_config(cfg_path)
    target = target or cfg.get("target", "Q1")
    if target not in LEVELS:
        print(f"pcb-craft-check: target {target!r} is not one of {', '.join(LEVELS)}", file=sys.stderr)
        return 2

    results = []
    with Quiet():
        b = Board(path)
        checks_silk.check_refdes(b, results)
        checks_silk.check_pin1(b, results)
        checks_silk.check_power_marks(b, results)
        checks_silk.check_silk_edge(b, results)
        checks_silk.check_markings(b, cfg, results)
        checks_mech.check_placement(b, results)
        checks_mech.check_symmetry(b, cfg, results)
        checks_mech.check_mounting(b, results)
        checks_copper.check_copper(b, results)
        checks_copper.check_zones(b, results)
        docscheck.check_docs(b, results)
        flexcheck.check(b, cfg, results, flexcheck.notes_text(b.board))
    if not no_drc:
        fold_drc(path, results)

    results.sort(key=order)

    gate = render(path, results, target, as_json, cfg_path, no_drc)
    return 1 if gate else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
