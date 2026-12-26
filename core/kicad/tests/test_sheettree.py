"""core/kicad/sheettree.py: the sheets a root schematic reaches. KiCad resolves a sheet's Sheetfile against the
folder of the sheet that holds it (checked with kicad-cli 10: a grandchild's parts are in the netlist only when its
Sheetfile names it from its parent's folder). Python 3.9 (KiCad's)."""
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import sheettree  # noqa: E402


class Files(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def write(self, rel, *children):
        path = os.path.join(self.tmp, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("(kicad_sch " + " ".join(f'(sheet (property "Sheetfile" "{c}"))' for c in children) + ")")

    def test_block_folders_and_their_sub_sheets(self):
        self.write("top.kicad_sch", "io/io.kicad_sch", "power.kicad_sch")
        self.write("power.kicad_sch")
        self.write("io/io.kicad_sch", "io-pull.kicad_sch")
        self.write("io/io-pull.kicad_sch")
        self.write("io-pull.kicad_sch")                    # a stray copy at the top is not the child
        self.write("stray/unreached.kicad_sch")
        self.assertEqual(sheettree.files(os.path.join(self.tmp, "top.kicad_sch")),
                         ["io/io-pull.kicad_sch", "io/io.kicad_sch", "power.kicad_sch", "top.kicad_sch"])

    def test_a_sheet_used_twice_and_a_missing_one(self):
        self.write("top.kicad_sch", "a.kicad_sch", "a.kicad_sch", "gone.kicad_sch")
        self.write("a.kicad_sch", "../top.kicad_sch")       # a loop back up is read once
        self.assertEqual(sheettree.files(os.path.join(self.tmp, "top.kicad_sch")), ["a.kicad_sch", "top.kicad_sch"])

    def test_a_sheet_outside_the_root_folder_is_not_followed(self):
        self.write("p/top.kicad_sch", "../outside.kicad_sch")
        self.write("outside.kicad_sch")
        self.assertEqual(sheettree.files(os.path.join(self.tmp, "p", "top.kicad_sch")), ["top.kicad_sch"])

    def test_a_sheet_reached_through_a_link_is_refused(self):
        # a link could point a project's sheet anywhere: the tree is read only from the project's own files
        self.write("top.kicad_sch", "io/io.kicad_sch")
        self.write("elsewhere/io.kicad_sch")
        os.makedirs(os.path.join(self.tmp, "io"))
        os.symlink(os.path.join(self.tmp, "elsewhere", "io.kicad_sch"), os.path.join(self.tmp, "io", "io.kicad_sch"))
        with self.assertRaisesRegex(ValueError, "io/io.kicad_sch.*link"):
            sheettree.files(os.path.join(self.tmp, "top.kicad_sch"))

    def test_a_folder_reached_through_a_link_is_refused(self):
        self.write("top.kicad_sch", "io/io.kicad_sch")
        self.write("elsewhere/io.kicad_sch")
        os.symlink(os.path.join(self.tmp, "elsewhere"), os.path.join(self.tmp, "io"))
        with self.assertRaisesRegex(ValueError, "link"):
            sheettree.files(os.path.join(self.tmp, "top.kicad_sch"))
        os.remove(os.path.join(self.tmp, "elsewhere", "io.kicad_sch"))   # a link to nowhere is refused too
        with self.assertRaisesRegex(ValueError, "link"):
            sheettree.files(os.path.join(self.tmp, "top.kicad_sch"))


if __name__ == "__main__":
    unittest.main()
