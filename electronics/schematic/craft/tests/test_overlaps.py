"""overlaps.zones on a sheet the schematic generator wrote (fixtures/zones/clean.kicad_sch, a copy of
electronics/schematic/gen's fixture golden) and on the same sheet with its notes moved onto the title block;
importing overlaps leaves sys.path alone; the command line refuses a missing schematic."""
import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ZONES = os.path.join(HERE, "fixtures", "zones")
GEN_BOARD = os.path.join(HERE, "..", "..", "gen", "tests", "fixtures", "board", "hardware", "fixture-board")


def load():
    import importlib.util
    spec = importlib.util.spec_from_file_location("overlaps_under_test", os.path.join(HERE, "..", "overlaps.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Zones(unittest.TestCase):
    def test_generated_sheet_is_clear(self):
        self.assertEqual(load().zones(os.path.join(ZONES, "clean.kicad_sch")), [])

    def test_notes_on_the_title_block(self):
        found = load().zones(os.path.join(ZONES, "notes-in-title-block.kicad_sch"))
        self.assertTrue(any("notes" in f and "title block" in f for f in found), found)

    def test_import_leaves_sys_path_alone(self):
        before = list(sys.path)
        load()
        self.assertEqual(sys.path, before)

    def test_every_sheet_the_root_reaches_in_block_folders(self):
        # the generator's fixture keeps blk.io and its sub-sheet in io/; a collision on the sub-sheet is found
        # there, and a stray sheet the root does not reach is not read
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        for rel in ("fixture-board.kicad_sch", "power.kicad_sch", "io/io.kicad_sch"):
            os.makedirs(os.path.dirname(os.path.join(tmp, rel)), exist_ok=True)
            shutil.copy(os.path.join(GEN_BOARD, rel), os.path.join(tmp, rel))
        shutil.copy(os.path.join(ZONES, "notes-in-title-block.kicad_sch"), os.path.join(tmp, "io", "io-pull.kicad_sch"))
        shutil.copy(os.path.join(ZONES, "notes-in-title-block.kicad_sch"), os.path.join(tmp, "stray.kicad_sch"))
        svg = os.path.join(tmp, "svg")
        os.makedirs(svg)
        mod, out = load(), io.StringIO()
        self.assertEqual(sorted(mod.sheets(os.path.join(tmp, "fixture-board.kicad_sch"))),
                         ["fixture-board.kicad_sch", "io/io-pull.kicad_sch", "io/io.kicad_sch", "power.kicad_sch"])
        with contextlib.redirect_stdout(out):
            self.assertEqual(mod.main(["overlaps.py", os.path.join(tmp, "fixture-board.kicad_sch"), svg]), 1)
        self.assertIn("io/io-pull.kicad_sch:", out.getvalue())
        self.assertNotIn("stray", out.getvalue())

    def test_a_sheet_reached_through_a_link_is_refused_before_plotting(self):
        tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        for rel in ("fixture-board.kicad_sch", "power.kicad_sch", "io/io.kicad_sch", "io/io-pull.kicad_sch"):
            os.makedirs(os.path.dirname(os.path.join(tmp, rel)), exist_ok=True)
            shutil.copy(os.path.join(GEN_BOARD, rel), os.path.join(tmp, rel))
        os.rename(os.path.join(tmp, "io", "io-pull.kicad_sch"), os.path.join(tmp, "pull-elsewhere.kicad_sch"))
        os.symlink(os.path.join(tmp, "pull-elsewhere.kicad_sch"), os.path.join(tmp, "io", "io-pull.kicad_sch"))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):     # no SVG folder: the refusal comes before kicad-cli plots
            self.assertEqual(load().main(["overlaps.py", os.path.join(tmp, "fixture-board.kicad_sch")]), 2)
        self.assertIn("error input.unsafe", err.getvalue())
        self.assertIn("io/io-pull.kicad_sch", err.getvalue())

    def test_usage(self):
        self.assertEqual(load().main(["overlaps.py"]), 2)
        self.assertEqual(load().main(["overlaps.py", os.path.join(ZONES, "missing.kicad_sch")]), 2)


if __name__ == "__main__":
    unittest.main()
