"""Step stencil: the stepped parts print at the step's thickness, and every other aperture on their side keeps the
step edge's keep-out."""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import stencil  # noqa: E402
import step  # noqa: E402

BOARD = os.path.join(HERE, "fixtures", "step.kicad_pcb")


class Step(unittest.TestCase):
    def setUp(self):
        self.rows = stencil.apertures(BOARD)

    def test_aperture_extents_in_board_coordinates(self):
        c3 = [r for r in self.rows if r["ref"] == "C3"]
        # C3 turned 90 degrees: its pads sit above and below y 11.9, each 0.5 wide in x and 0.6 tall in y
        self.assertEqual(sorted(round(r["cy"], 3) for r in c3), [11.4, 12.4])
        self.assertAlmostEqual(c3[0]["hx"], 0.25)
        self.assertAlmostEqual(c3[0]["hy"], 0.3)

    def test_default_keepout_scales_with_the_step(self):
        self.assertAlmostEqual(step.default_keepout(0.10, 0.08), 0.72)

    def test_gaps_and_verdicts(self):
        res = {(r["near"], r["pad"]): r for r in step.keepout(self.rows, {"U1"}, 0.72)}
        self.assertAlmostEqual(res[("C1", "1")]["gap"], 11.2 - 10.625)    # under K: fail
        self.assertEqual(res[("C1", "1")]["result"], "fail")
        self.assertAlmostEqual(res[("C3", "2")]["gap"], 11.1 - 10.625)    # C3 pad 2 spans y 11.1-11.7
        self.assertEqual(res[("C3", "2")]["result"], "fail")
        self.assertNotIn(("C2", "1"), res)       # 2.575 mm, over 2K: not listed
        self.assertNotIn(("C4", "1"), res)       # other side

    def test_warn_between_k_and_2k(self):
        res = {(r["near"], r["pad"]): r for r in step.keepout(self.rows, {"U1"}, 0.4)}
        self.assertEqual(res[("C1", "1")]["result"], "warn")

    def test_stepped_apertures_use_the_step_thickness(self):
        m = stencil.matrix(self.rows, 0.10, 0.66, step_refs={"U1"}, step_t=0.08)
        u1 = [r for r in m if r["ref"] == "U1"][0]
        self.assertAlmostEqual(u1["thickness"], 0.08)
        self.assertAlmostEqual(u1["area_ratio"], round(0.25 / (4 * 0.08), 3))
        self.assertEqual(u1["result"], "pass")

    def test_cli(self):
        self.assertEqual(stencil.main([BOARD, "--thickness", "0.10", "--step", "U1", "--step-thickness", "0.08"]), 1)
        self.assertEqual(stencil.main([BOARD, "--thickness", "0.10", "--step", "U1", "--step-thickness", "0.08",
                                       "--keepout", "0.3"]), 0)


if __name__ == "__main__":
    unittest.main()
