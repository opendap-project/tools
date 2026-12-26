"""The schematic engine on the fixture board (fixtures/board: board.py, the plugin, and hardware/fixture-board/,
its schematic.toml and committed outputs): `generate --check` finds every output current, a run writes the same
bytes as committed, a nested sheet carries the bus alias, and the configuration is the only board input.

Regenerate the fixture's outputs after a deliberate change, and review their diff:
    python3 generate.py generate tests/fixtures/board/hardware/fixture-board/schematic.toml
"""

import contextlib
import io
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
GEN = os.path.dirname(HERE)
sys.path.insert(0, os.path.dirname(GEN))       # electronics/schematic: the gen package
sys.path.insert(0, GEN)
for _k in [k for k in os.environ if k.startswith("GIT_")]:   # tests never inherit a hook's GIT_* (HL-64)
    del os.environ[_k]

import generate  # noqa: E402
from gen import config, files, library, sx  # noqa: E402

BOARD = os.path.join(HERE, "fixtures", "board")
CONFIG = os.path.join(BOARD, "hardware", "fixture-board", "schematic.toml")
OUTPUTS = ["../lib/symbols/Fixture_Local.kicad_sym", "fixture-board.kicad_sch", "power.kicad_sch", "io.kicad_sch",
           "io-pull.kicad_sch", "fixture-board.kicad_pro", "sym-lib-table", "fp-lib-table"]


def run(*args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        status = generate.main(list(args))
    return status, out.getvalue()


def setup_fixture():
    """The fixture's configuration loaded, as a generate run leaves it (for the unit tests below)."""
    status, out = run("generate", CONFIG, "--check", "--json")
    assert status == 0, out


class Golden(unittest.TestCase):
    def test_check_finds_every_output_current(self):
        status, out = run("generate", CONFIG, "--check", "--json")
        res = json.loads(out)
        self.assertEqual(status, 0, res)
        self.assertEqual(res["written"], OUTPUTS)
        self.assertEqual((res["zones"], res["differs"]), ([], []))

    def test_a_run_writes_the_committed_bytes(self):
        before = {}
        folder = os.path.dirname(CONFIG)
        for rel in OUTPUTS:
            with open(os.path.join(folder, rel), "rb") as fh:
                before[rel] = fh.read()
        try:
            self.assertEqual(run("generate", CONFIG)[0], 0)
            for rel in OUTPUTS:
                with open(os.path.join(folder, rel), "rb") as fh:
                    self.assertEqual(fh.read(), before[rel], rel)
        finally:
            for rel, data in before.items():
                with open(os.path.join(folder, rel), "wb") as fh:
                    fh.write(data)

    def test_nested_sheet_carries_the_bus_alias(self):
        folder = os.path.dirname(CONFIG)
        with open(os.path.join(folder, "io.kicad_sch"), encoding="utf-8") as fh:
            io_ = fh.read()
        with open(os.path.join(folder, "io-pull.kicad_sch"), encoding="utf-8") as fh:
            pull = fh.read()
        self.assertIn('(property "Sheetfile" "io-pull.kicad_sch"', io_)
        self.assertIn('(pin "{CTRL}" bidirectional', io_)
        self.assertIn('(hierarchical_label "{CTRL}"', pull)
        self.assertIn('"Value" "100 nF"', pull)           # the catalog's compaction


class Configuration(unittest.TestCase):
    def test_unconfigured_engine_refuses(self):
        saved = config._current
        config._current = None
        try:
            with self.assertRaises(RuntimeError):
                config.get()
        finally:
            config._current = saved

    def test_libraries_in_table_order(self):
        setup_fixture()
        self.assertEqual(list(library.LIBS), ["opendap-fixture", "Fixture_Local", "Device", "power"])
        self.assertEqual([k for _, k in library.LIBS.values()], ["opendap", "local", "stock", "stock"])

    def test_project_file_keeps_the_text_variables_order(self):
        setup_fixture()
        pro = files.project_file([], [], "wks", None, {"B": "2", "A": "1"}, {"unconnected_items": "warning"})
        self.assertLess(pro.index('"B": "2"'), pro.index('"A": "1"'))
        self.assertIn('"filename": "fixture-board.kicad_pro"', pro)
        self.assertIn('"unconnected_items": "warning"', pro)

    def test_unknown_netclass_pattern_refused(self):
        with self.assertRaises(SystemExit):
            files.netclasses(os.path.join(BOARD, "hardware", "netclasses.toml"), {"Nope": ["X"]})


class Formatting(unittest.TestCase):
    def test_numbers_and_strings(self):
        self.assertEqual([sx.n(0), sx.n(-0.0), sx.n(2.0), sx.n(1.27), sx.n(1.000049)], ["0", "0", "2", "1.27", "1"])
        self.assertEqual(sx.q('a "b"\\\n'), '"a \\"b\\"\\\\\\n"')

    def test_reader_round_trip(self):
        node = sx.parse('(symbol "R" (property "Value" "a \\"q\\"") (pin "1"))')
        self.assertEqual(sx.val(node, "property"), "Value")
        self.assertEqual(sx.kid(node, "property")[2], 'a "q"')
        self.assertEqual(len(sx.kids(node, "pin")), 1)


if __name__ == "__main__":
    unittest.main()
