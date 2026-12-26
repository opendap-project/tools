"""The schematic engine on the fixture board (fixtures/board/board.py): the files it writes equal the goldens
byte for byte, a second run writes the same bytes, and the configuration is the only board input.

Regenerate the goldens after a deliberate change, and review their diff:
    UPDATE_GOLDEN=1 python3 -m unittest discover tests
"""

import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))       # electronics/schematic: the gen package
sys.path.insert(0, os.path.join(HERE, "fixtures", "board"))

import board  # noqa: E402
from gen import config, files, library, sx  # noqa: E402

GOLDEN = os.path.join(HERE, "golden")


def build():
    out = tempfile.mkdtemp()
    names = board.build(out)
    return out, names


class Golden(unittest.TestCase):
    def test_files_equal_the_goldens(self):
        out, names = build()
        try:
            if os.environ.get("UPDATE_GOLDEN"):
                shutil.rmtree(GOLDEN, ignore_errors=True)
                shutil.copytree(out, GOLDEN)
            self.assertEqual(sorted(names), sorted(os.listdir(GOLDEN)))
            for name in names:
                with open(os.path.join(out, name), "rb") as a, open(os.path.join(GOLDEN, name), "rb") as b:
                    self.assertEqual(a.read(), b.read(), name)
        finally:
            shutil.rmtree(out)

    def test_a_second_run_writes_the_same_bytes(self):
        out1, names = build()
        out2, _ = build()
        try:
            for name in names:
                with open(os.path.join(out1, name), "rb") as a, open(os.path.join(out2, name), "rb") as b:
                    self.assertEqual(a.read(), b.read(), name)
        finally:
            shutil.rmtree(out1)
            shutil.rmtree(out2)

    def test_nested_sheet_carries_the_bus_alias(self):
        out, _ = build()
        try:
            with open(os.path.join(out, "io.kicad_sch"), encoding="utf-8") as fh:
                io = fh.read()
            with open(os.path.join(out, "io-pull.kicad_sch"), encoding="utf-8") as fh:
                pull = fh.read()
            self.assertIn('(property "Sheetfile" "io-pull.kicad_sch"', io)
            self.assertIn('(pin "{CTRL}" bidirectional', io)
            self.assertIn('(hierarchical_label "{CTRL}"', pull)
            self.assertIn('"Value" "100 nF"', pull)           # the catalog's compaction
        finally:
            shutil.rmtree(out)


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
        board.setup()
        self.assertEqual(list(library.LIBS), ["opendap-fixture", "Fixture_Local", "Device", "power"])
        self.assertEqual([k for _, k in library.LIBS.values()], ["opendap", "local", "stock", "stock"])

    def test_project_file_keeps_the_text_variables_order(self):
        board.setup()
        pro = files.project_file([], [], "wks", None, {"B": "2", "A": "1"}, {"unconnected_items": "warning"})
        self.assertLess(pro.index('"B": "2"'), pro.index('"A": "1"'))
        self.assertIn('"filename": "fixture-board.kicad_pro"', pro)
        self.assertIn('"unconnected_items": "warning"', pro)

    def test_unknown_netclass_pattern_refused(self):
        with self.assertRaises(SystemExit):
            files.netclasses(os.path.join(HERE, "fixtures", "board", "hardware", "netclasses.toml"), {"Nope": ["X"]})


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
