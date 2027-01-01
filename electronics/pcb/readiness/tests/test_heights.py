"""Part heights from each footprint's 3D model, for the second-side mass bound (odw pcb readiness --model-heights)."""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import heights  # noqa: E402

FX = os.path.join(HERE, "fixtures", "heights")
BOARD = os.path.join(FX, "board.kicad_pcb")


class Heights(unittest.TestCase):
    def setUp(self):
        self.h = heights.model_heights(BOARD, lambda p: p.replace("${FIXTURE}", FX))

    def test_step_extent(self):
        self.assertEqual(heights.step_extent(os.path.join(FX, "box.step")), (0.0, 0.8, 1.0))

    def test_offset_and_scale(self):
        self.assertAlmostEqual(self.h["U1"]["height"], 0.9)          # 0.8 + 0.1 offset
        self.assertAlmostEqual(self.h["U2"]["height"], 1.6)          # 0.8 x 2
        self.assertEqual((self.h["U1"]["side"], self.h["U2"]["side"]), ("front", "back"))

    def test_a_model_turned_about_x_or_y_takes_its_largest_extent(self):
        self.assertAlmostEqual(self.h["U3"]["height"], 1.0)

    def test_no_readable_model_no_height(self):
        self.assertNotIn("U4", self.h)
        self.assertNotIn("U5", self.h)


if __name__ == "__main__":
    unittest.main()
