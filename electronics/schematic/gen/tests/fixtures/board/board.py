"""A fixture board for the schematic engine: three blocks, one nested two levels deep, a bus alias, rails,
catalog parts, a project-local symbol, a second source and a board swap. build(out) writes its project."""

from __future__ import annotations

import os
import types
import uuid

from gen import config, files, library
from gen import drawparts as dp
from gen import drawtables as dt
from gen import layout as lo
from gen.hierarchy import Project

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = "fixture-board"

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


def setup():
    return config.configure(config.Config(
        project=PROJECT, namespace=uuid.UUID("6b1d3c4e-0a7f-4e5b-9c2d-1f0e8a7b6c5d"),
        date="2026-12-26", rev="A", holder="The OpenDAP Project", rails=["GND", "V3V3", "VBUS"],
        libraries=config.Libraries(
            kicad_dir=os.path.join(HERE, "libs", "kicad"), stock_dir=os.path.join(HERE, "stock"),
            stock=["Device", "power"], local="Fixture_Local",
            local_symbols=os.path.join(HERE, "hardware", "lib", "symbols", "Fixture_Local.kicad_sym"),
            fp_stock=["Capacitor_SMD", "Resistor_SMD"], second_sources={"FX1": "Fixture Parts FX1-B"}),
        catalog=types.SimpleNamespace(parts=PARTS, fields=fields, compact=compact), on_place=on_place))


def draw_power(s):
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


def draw_io(s):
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


def draw_pull(s):
    fl = lo.Flow(s)
    m = s.mark()
    g = lo.Group(s, "Pull-up")
    g.add(lo.prow(s, 30.48, 50.8, [("R_10k", "V3V3", "CTRL_B"), ("C_1u", "V3V3", "GND")]))
    fl.place(m, g.close())
    s.rail_rows = [["V3V3", "C_100n", "the compacted part"]]


def build(out):
    """Draw the fixture board and write its project into `out`; returns the file names written."""
    setup()
    proj = Project()
    proj.aliases = {"CTRL": ["CTRL_A", "CTRL_B"]}
    root = proj.sheet(PROJECT + ".kicad_sch", "root", "Block diagram", "The fixture's blocks", "A3")
    power = proj.sheet("power.kicad_sch", "blk.power", "Power", "Regulator and decoupling")
    io = proj.sheet("io.kicad_sch", "blk.io", "IO", "Control lines and the local part")
    pull = proj.sheet("io-pull.kicad_sch", "blk.io-pull", "IO pull-up", "The pull-up of CTRL_B")
    rows = [("Power", [power]), ("IO and its pull-up", [io])]
    proj.number([root, power, io, pull])
    for s in proj.sheets:
        s.base = int(s.page) * 100
    draw_power(power)
    draw_io(io)
    draw_pull(pull)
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
    os.makedirs(out, exist_ok=True)
    written = []
    for s in proj.sheets:
        written.append(_write(out, s.name, proj.render(s)))
    classes, pats = files.netclasses(os.path.join(HERE, "hardware", "netclasses.toml"), {"Signal": ["CTRL_*"]})
    tv = {"OPENDAP_PROJECT": "Fixture", "OPENDAP_BASE_VARIANT": "full"}
    written.append(_write(out, PROJECT + ".kicad_pro", files.project_file(
        classes, pats, "${ODAP_LIBS_DIR}/kicad/drawing-sheets/opendap.kicad_wks", proj.aliases, tv,
        {"unconnected_items": "warning"})))
    written.append(_write(out, "sym-lib-table", files.sym_table()))
    written.append(_write(out, "fp-lib-table", files.fp_table()))
    unused = sorted(set(library.SECOND_SOURCES) - library.SECOND_SOURCES_USED)
    assert not unused, unused
    return written


def _write(out, name, text):
    with open(os.path.join(out, name), "w", encoding="utf-8") as fh:
        fh.write(text)
    return name
