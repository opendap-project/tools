"""A fixture board plugin for the schematic engine (plugin API 1): three blocks, one nested two levels deep,
a bus alias, rails, catalog parts, a project-local symbol it writes itself, a second source and a board swap.
Run by `odw sch generate hardware/fixture-board/schematic.toml`."""

from __future__ import annotations

import types

API = 1
PROJECT = "fixture-board"
LOCAL_LIB = "../lib/symbols/Fixture_Local.kicad_sym"
E = "(effects (font (size 1.27 1.27)))"
LOCAL_SYMBOLS = f"""(kicad_symbol_lib (version 20241209) (generator "fixture")
  (symbol "LOCAL1" (pin_names (offset 1.016)) (exclude_from_sim no) (in_bom yes) (on_board yes)
    (property "Reference" "U" (at 0 5.08 0) {E})
    (property "Value" "LOCAL1" (at 0 -5.08 0) {E})
    (property "Footprint" "" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))
    (property "Datasheet" "~" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))
    (symbol "LOCAL1_0_1" (rectangle (start -5.08 2.54) (end 5.08 -2.54) (stroke (width 0.254) (type default)) (fill (type background))))
    (symbol "LOCAL1_1_1"
      (pin input line (at -7.62 0 0) (length 2.54) (name "A" {E}) (number "1" {E}))
      (pin input line (at 7.62 0 180) (length 2.54) (name "B" {E}) (number "2" {E}))))
)
"""

PARTS = {
    "C_100n": {"kind": "C", "value": "100 nF", "spec": "16 V X7R", "Footprint": "Capacitor_SMD:C_0402_1005Metric",
               "Manufacturer": "Fixture Parts", "MPN": "C100N"},
    "C_1u": {"kind": "C", "value": "1 µF", "Footprint": "Capacitor_SMD:C_0402_1005Metric",
             "Manufacturer": "Fixture Parts", "MPN": "C1U"},
    "R_10k": {"kind": "R", "value": "10 kΩ", "Footprint": "Resistor_SMD:R_0402_1005Metric",
              "Manufacturer": "Fixture Parts", "MPN": "R10K"},
    "R_100k": {"kind": "R", "value": "100 kΩ", "Footprint": "Resistor_SMD:R_0402_1005Metric",
               "Manufacturer": "Fixture Parts", "MPN": "R100K"},
}


def fields(key, block, **extra):
    p = PARTS[key]
    f = {k: p[k] for k in ("Footprint", "Manufacturer", "MPN") if k in p}
    f["Block"] = block
    f.update(extra)
    return f


def compact(key, block, top, bottom):
    """The board's own compaction: the 1 µF on V3V3 takes the 100 nF's place in blk.io-pull."""
    return "C_100n" if key == "C_1u" and block == "blk.io-pull" and top == "V3V3" else key


def on_place(block, ref, f, value):
    """The board's swap at placement: a 100 kΩ in blk.power is marked as checked."""
    if value == "100 kΩ" and block == "blk.power":
        f = dict(f, Checked="yes")
    return f


def setup(api):
    api.configure(rails=["GND", "V3V3", "VBUS"], second_sources={"FX1": "Fixture Parts FX1-B"},
                  catalog=types.SimpleNamespace(parts=PARTS, fields=fields, compact=compact), on_place=on_place)
    api.write(LOCAL_LIB, LOCAL_SYMBOLS)        # the project-local library, written before it is read
    api.library.reset_local()


def draw_power(s, api):
    dp, dt, lo = api.drawparts, api.drawtables, api.layout
    fl = lo.Flow(s)
    m = s.mark()
    g = lo.Group(s, "Regulator")
    pl = dp.ic(s, "opendap-fixture", "FX1", 50.8, 50.8, {"VIN": "VBUS", "EN": "CTRL_A", "GND": "GND",
                                                       "VOUT": "V3V3", "PG": "PWR_GOOD"})
    s.flag_mid(pl, "VIN", "up")         # VBUS and GND come from off the board: their PWR_FLAGs on the stubs
    s.flag_mid(pl, "GND", "right")
    g.add(pl.bbox)
    fl.place(m, g.close())
    m = s.mark()
    g = lo.Group(s, "Decoupling")
    x = dp.decouple(s, "V3V3", ["C_100n", "C_1u"], 30.48, 101.6, s.block)
    g.add((25.4, 96.52, x, 121.92))
    fl.place(m, g.close())
    m = s.mark()
    g = lo.Group(s, "Feedback")
    g.add(dp.divider(s, 50.8, 50.8, "V3V3", "FB", "GND", "R_100k", "R_10k"))
    fl.place(m, g.close())
    s.rail_rows = [["V3V3", "C_100n, C_1u", "fixture rail"], ["VBUS", "-", "fixture input"]]
    s.iface_rows = [["CTRL_A", "in", "pulled down"], ["PWR_GOOD", "out", "low"]]
    dt.corner_notes(s, ["1. A fixture block: the regulator, its decoupling and its feedback."])


def draw_io(s, api):
    dp, lo = api.drawparts, api.layout
    fl = lo.Flow(s)
    m = s.mark()
    g = lo.Group(s, "Control")
    g.add(lo.prow(s, 30.48, 50.8, [("R_10k", "CTRL_A", "GND"), ("R_10k", "PWR_GOOD", "LED_K")]))
    fl.place(m, g.close())
    m = s.mark()
    g = lo.Group(s, "Local part")
    pl = dp.ic(s, "Fixture_Local", "LOCAL1", 50.8, 50.8, {"A": "LED_K", "B": "CTRL_B"})
    g.add(pl.bbox)
    fl.place(m, g.close())
    m = s.mark()
    g = lo.Group(s, "Filter")
    dp.two_pin_h(s, "C_100n", 50.8, 50.8, "LED_K", "GND", s.block)     # a ground on a side pin: the longer stub
    g.add(lo.hbox(50.8, 50.8, "C_100n", "LED_K", "GND"))
    fl.place(m, g.close())
    s.iface_rows = [["CTRL_B", "out", "high"]]


def draw_pull(s, api):
    lo = api.layout
    fl = lo.Flow(s)
    m = s.mark()
    g = lo.Group(s, "Pull-up")
    g.add(lo.prow(s, 30.48, 50.8, [("R_10k", "V3V3", "CTRL_B"), ("C_1u", "V3V3", "GND")]))
    fl.place(m, g.close())
    s.rail_rows = [["V3V3", "C_100n", "the compacted part"]]


def build(proj, api):
    """Draw the fixture board and write its project through api (plugin API 1)."""
    setup(api)
    dp, dt, lo, files, library = api.drawparts, api.drawtables, api.layout, api.files, api.library
    proj.aliases = {"CTRL": ["CTRL_A", "CTRL_B"]}
    root = proj.sheet(PROJECT + ".kicad_sch", "root", "Block diagram", "The fixture's blocks", "A3")
    power = proj.sheet("power.kicad_sch", "blk.power", "Power", "Regulator and decoupling")
    sub = "" if api.options.get("flat") else "io/"      # a block and its sub-sheet in a folder of their own
    io = proj.sheet(sub + "io.kicad_sch", "blk.io", "IO", "Control lines and the local part")
    pull = proj.sheet(sub + "io-pull.kicad_sch", "blk.io-pull", "IO pull-up", "The pull-up of CTRL_B")
    rows = [("Power", [power]), ("IO and its pull-up", [io])]
    proj.number([root, power, io, pull])
    for s in proj.sheets:
        s.base = int(s.page) * 100
    draw_power(power, api)
    draw_io(io, api)
    draw_pull(pull, api)
    for s in (power, io, pull):
        dt.finalize_tables(s)
        dp.local_flags(s)
    root.child(power, 0, 0, w=25.4)
    root.child(io, 0, 0, w=25.4)
    io.child(pull, 0, 0, w=50.8)
    proj.resolve()
    proj.apply_aliases()
    proj.layout_children()
    lo.layout_rows(root, rows)
    lo.check_reading(root)
    lo.layout_column(io, start=27.94, x=25.4, y_max=160.0)
    proj.assign_paths()
    lo.draw_root(root, ["1. A fixture of the schematic engine."])
    api.render(proj)
    classes, pats = files.netclasses(api.source("../netclasses.toml"), {"Signal": ["CTRL_*"]})
    tv = {"OPENDAP_PROJECT": "Fixture", "OPENDAP_BASE_VARIANT": "full"}
    api.write(PROJECT + ".kicad_pro", files.project_file(
        classes, pats, "${ODAP_LIBS_DIR}/kicad/drawing-sheets/opendap.kicad_wks", proj.aliases, tv,
        {"unconnected_items": "warning"}))
    api.write("sym-lib-table", files.sym_table())
    api.write("fp-lib-table", files.fp_table())
    api.remove("stale.kicad_sch")              # an output an older run wrote: removed, or reported by the check
    unused = sorted(set(library.SECOND_SOURCES) - library.SECOND_SOURCES_USED)
    if unused:
        raise SystemExit(f"fixture: second sources the board does not place: {unused}")
