"""odw pcb stencil: each paste aperture's area ratio (area / wall area) and paste volume on a uniform stencil."""

import math
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import stencil  # noqa: E402

BOARD = os.path.join(HERE, "fixtures", "shapes.kicad_pcb")
T = 0.10


class Geometry(unittest.TestCase):
    def test_shapes(self):
        a, p = stencil.area_perimeter("rect", 0.6, 0.5)
        self.assertAlmostEqual(a, 0.30)
        self.assertAlmostEqual(p, 2.2)
        a, p = stencil.area_perimeter("circle", 0.25, 0.25)
        self.assertAlmostEqual(a, math.pi * 0.25 ** 2 / 4)
        self.assertAlmostEqual(p, math.pi * 0.25)
        r = 0.25 * 0.5
        a, p = stencil.area_perimeter("roundrect", 0.6, 0.5, rratio=0.25)
        self.assertAlmostEqual(a, 0.30 - (4 - math.pi) * r * r)
        self.assertAlmostEqual(p, 2.2 - 8 * r + 2 * math.pi * r)
        a, p = stencil.area_perimeter("oval", 3.0, 1.0)
        self.assertAlmostEqual(a, 2.0 * 1.0 + math.pi / 4)
        self.assertAlmostEqual(p, 2 * 2.0 + math.pi)

    def test_polygon(self):
        a, p = stencil.polygon_area_perimeter([(-0.5, -0.5), (0.5, -0.5), (0.5, 0.5), (-0.5, 0.5)])
        self.assertAlmostEqual(a, 1.0)
        self.assertAlmostEqual(p, 4.0)

    def test_circle_ratio_is_d_over_4t(self):
        a, p = stencil.area_perimeter("circle", 0.25, 0.25)
        self.assertAlmostEqual(stencil.area_ratio(a, p, T), 0.625)


class Board(unittest.TestCase):
    def setUp(self):
        self.rows = stencil.apertures(BOARD)
        self.by = {(r["ref"], r["pad"]): r for r in self.rows}

    def test_only_fitted_paste_pads(self):
        self.assertIn(("U1", "A1"), self.by)
        self.assertNotIn(("U1", "A2"), self.by)        # no paste layer
        self.assertNotIn(("J1", "H1"), self.by)        # through-hole, no paste
        self.assertNotIn(("R9", "1"), self.by)          # not fitted: the fab package drops its paste

    def test_sides(self):
        self.assertEqual(self.by[("U1", "A1")]["side"], "B")
        self.assertEqual(self.by[("C1", "1")]["side"], "F")

    def test_margins(self):
        self.assertAlmostEqual(self.by[("J1", "S1")]["w"], 3.1)             # margin 0.05 per side
        self.assertAlmostEqual(self.by[("J1", "S1")]["h"], 1.1)
        self.assertAlmostEqual(self.by[("J1", "S2")]["w"], 2.0 * 0.8)       # ratio -0.1 per side
        self.assertAlmostEqual(self.by[("J1", "S2")]["h"], 1.0 * 0.8)

    def test_custom_pad_uses_its_polygon(self):
        self.assertAlmostEqual(self.by[("U2", "")]["area"], 1.0)

    def test_verdicts(self):
        m = stencil.matrix(self.rows, T, 0.66)
        by = {(r["ref"], r["pad"]): r for r in m}
        self.assertEqual(by[("U1", "A1")]["result"], "fail")               # 0.625
        self.assertEqual(by[("J1", "S1")]["result"], "pass")
        self.assertAlmostEqual(by[("J1", "S1")]["volume_mm3"], by[("J1", "S1")]["area"] * T)

    def test_cli_exit_and_csv(self):
        r = subprocess.run([sys.executable, os.path.join(os.path.dirname(HERE), "stencil.py"), BOARD,
                            "--thickness", "0.10", "--json"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stderr)                          # one aperture fails
        import json
        s = json.loads(r.stdout)
        self.assertEqual((s["fail"], s["apertures"]), (1, 6))

    def test_cli_runs_isolated_like_odw_pcb(self):
        # odw-pcb runs the engine with -P, which drops the script's folder from sys.path.
        r = subprocess.run([sys.executable, "-P", os.path.join(os.path.dirname(HERE), "stencil.py"), BOARD,
                            "--thickness", "0.10", "--json"], capture_output=True, text=True)
        self.assertNotIn("ModuleNotFoundError", r.stderr)
        self.assertEqual(r.returncode, 1, r.stderr)


if __name__ == "__main__":
    unittest.main()
