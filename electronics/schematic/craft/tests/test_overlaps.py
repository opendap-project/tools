"""overlaps.zones on a sheet the schematic generator wrote (fixtures/zones/clean.kicad_sch, a copy of
electronics/schematic/gen's fixture golden) and on the same sheet with its notes moved onto the title block;
importing overlaps leaves sys.path alone; the command line refuses a missing schematic."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ZONES = os.path.join(HERE, "fixtures", "zones")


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

    def test_usage(self):
        self.assertEqual(load().main(["overlaps.py"]), 2)
        self.assertEqual(load().main(["overlaps.py", os.path.join(ZONES, "missing.kicad_sch")]), 2)


if __name__ == "__main__":
    unittest.main()
