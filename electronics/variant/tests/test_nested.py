"""odw variant on a project whose blocks keep their sheets in folders of their own (the fixture's blk.sensor in
sensor/): the design files, the snapshot, the interface tables and the absent-state owners follow the sheet tree.
No KiCad; `test_variant.KiCadFixture` builds the same fixture with kicad-cli.
"""
import os
import shutil
import sys
import tempfile
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # electronics/ (HL-71)
sys.path.insert(0, os.path.join(ROOT, "variant"))
import absent  # noqa: E402
import build  # noqa: E402
import kicad  # noqa: E402

BOARD = os.path.join(ROOT, "variant", "tests", "fixtures", "variant", "board")


class NestedSheets(unittest.TestCase):
    """A block's sheets in a folder of their own (the fixture's blk.sensor in sensor/): KiCad resolves a Sheetfile
    against the folder of the sheet that holds it, and every reader of the project follows the sheet tree."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.proj = os.path.join(self.tmp, "tiny")
        shutil.copytree(os.path.join(BOARD, "hardware", "tiny"), self.proj)
        os.makedirs(os.path.join(self.proj, "pcb", "tests"))      # a board's tool folders are not its design
        open(os.path.join(self.proj, "pcb", "tests", "other.kicad_pcb"), "w").close()
        open(os.path.join(self.proj, "pcb", "tests", "unreached.kicad_sch"), "w").close()

    def test_design_files_follow_the_sheet_tree(self):
        files = build.design_files(self.proj, "tiny")
        self.assertIn("sensor/sensor.kicad_sch", files)
        self.assertIn("tiny.kicad_pcb", files)
        self.assertFalse([f for f in files if f.startswith("pcb/")], files)

    def test_snapshot_keeps_the_folders(self):
        dest = build.snapshot(os.path.join(self.proj, "tiny.kicad_pro"), os.path.join(self.tmp, "snap"))
        self.assertTrue(os.path.isfile(os.path.join(dest, "sensor", "sensor.kicad_sch")))
        self.assertFalse(os.path.exists(os.path.join(dest, "pcb")))

    def test_sheet_data_reads_nested_sheets(self):
        tables, _ = kicad.sheet_data(os.path.join(self.proj, "tiny.kicad_sch"))
        self.assertIn("sensor/sensor.kicad_sch", tables)

    def test_a_sub_sheet_names_its_file_from_its_parent(self):
        # a part on a block's sub-sheet carries the Sheetfile its parent wrote ("pull.kicad_sch"), the table its
        # path in the project ("io/pull.kicad_sch"): the two meet on the file's name
        cat = types.SimpleNamespace(blocks={}, owner=lambda b: ("blk.io", None) if b in ("blk.io-pull", "blk.io") else (None, None))
        comps = [{"sheetfile": "pull.kicad_sch", "fields": {"Block": "blk.io"}}]
        decl = absent.declarations(cat, comps, {"io/pull.kicad_sch": [("A", "Pulled up")]})
        self.assertIn("blk.io", decl)


if __name__ == "__main__":
    unittest.main()
