"""The consignment list: the lines a board consigns, from its fab-package BOM, with the house's published attrition."""

import csv
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import consign  # noqa: E402

FX = os.path.join(HERE, "fixtures", "consign")
BOM, LIST, HOUSE = (os.path.join(FX, f) for f in ("board-bom.csv", "consign.toml", "house.toml"))


class Consign(unittest.TestCase):
    def rows(self, boards=5):
        return {r["mpn"]: r for r in consign.rows(BOM, LIST, HOUSE, boards)}

    def test_attrition_by_package(self):
        r = self.rows(5)
        self.assertEqual(r["GRM155R71C104KA88D"]["supply"], 100)    # 3 x 5 = 15, +50 = 65, at least 100
        self.assertEqual(r["GRM033R61A105ME15D"]["supply"], 100)    # 0201 (its 0603 is the metric code)
        self.assertEqual(r["GRM188R61A105KA61D"]["supply"], 50)     # 5 + 30 = 35, at least 50 (Board:C_0603_...)
        self.assertEqual(r["DMG1012T-7"]["supply"], 50)             # SOT
        self.assertEqual(r["RK3566"]["supply"], 10)                 # 5 + 5

    def test_large_run_goes_over_the_minimum(self):
        self.assertEqual(self.rows(40)["GRM155R71C104KA88D"]["supply"], 170)   # 120 + 50

    def test_only_listed_lines_and_the_rule_cited(self):
        r = self.rows()
        self.assertNotIn("RC0402FR-0710KL", r)
        self.assertIn("P20", r["RK3566"]["rule"])
        self.assertEqual(r["GRM155R71C104KA88D"]["refs"], "C1,C2,C3")

    def test_a_consigned_mpn_missing_from_the_bom_is_an_error(self):
        with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as fh:
            fh.write('schema = "opendap.consignment/v1"\n[[line]]\nmpn = "NOPE"\nreason = "x"\n')
        try:
            with self.assertRaises(ValueError):
                consign.rows(BOM, fh.name, HOUSE, 5)
        finally:
            os.unlink(fh.name)

    def test_parts_and_quantities_only(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "b-consignment.csv")
            consign.write(out, consign.rows(BOM, LIST, HOUSE, 5), HOUSE)
            with open(out, newline="") as fh:
                head = next(csv.reader(fh))
        self.assertEqual(head, consign.COLUMNS)

    def test_cli(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "b-consignment.csv")
            r = subprocess.run([sys.executable, os.path.join(os.path.dirname(HERE), "consign.py"), BOM, LIST, HOUSE,
                                "--boards", "5", "--out", out], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(os.path.isfile(out))


class FabFlags(unittest.TestCase):
    """odw pcb fab takes --consign with --house and --boards, and refuses --consign alone."""

    def fab(self):
        sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
        import fab
        return fab

    def test_parse(self):
        o = self.fab().parse(["b.kicad_pro", "--consign", LIST, "--house", HOUSE, "--boards", "5"])
        self.assertEqual((o["consign"], o["house"], o["boards"]), (LIST, HOUSE, "5"))

    def test_consign_needs_house_and_boards(self):
        fab = self.fab()
        with tempfile.TemporaryDirectory() as d:
            pro = os.path.join(d, "b.kicad_pro")
            open(pro, "w").close()
            with self.assertRaises(fab.Stop) as e:
                fab.build([pro, "--consign", LIST])
            self.assertEqual(e.exception.status, 2)


if __name__ == "__main__":
    unittest.main()
