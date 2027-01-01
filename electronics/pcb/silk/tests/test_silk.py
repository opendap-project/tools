"""odw pcb silk: silk at the craft width, clear of pads and via lands, pin-1 marks kept (CRAFT-05, -07, -13)."""

import math
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import board  # noqa: E402
import lands  # noqa: E402
import silk  # noqa: E402
import silkgeom  # noqa: E402

TWO = os.path.join(HERE, "fixtures", "two.kicad_pcb")

LAND = """(footprint "D_TEST"
\t(layer "F.Cu")
\t(fp_line (start -1.61 -0.85) (end -1.61 0.85) (stroke (width 0.12) (type solid)) (layer "F.SilkS") (uuid "a"))
\t(fp_line (start -1.61 -0.85) (end 1.05 -0.85) (stroke (width 0.12) (type solid)) (layer "F.SilkS") (uuid "b"))
\t(fp_line (start -1.61 0.85) (end 1.05 0.85) (stroke (width 0.12) (type solid)) (layer "F.SilkS") (uuid "c"))
\t(fp_circle (center 0 0) (end 0.1 0) (stroke (width 0) (type solid)) (fill yes) (layer "F.SilkS") (uuid "d"))
\t(fp_rect (start -0.9 -0.7) (end 0.9 0.7) (stroke (width 0.1) (type solid)) (fill no) (layer "F.Fab"))
\t(fp_rect (start -1.6 -0.95) (end 1.6 0.95) (stroke (width 0.05) (type solid)) (fill no) (layer "F.CrtYd"))
\t(pad "1" smd roundrect (at -1.1 0) (size 0.5 0.5) (layers "F.Cu" "F.Paste" "F.Mask"))
\t(pad "2" smd roundrect (at 1.1 0) (size 0.5 0.5) (layers "F.Cu" "F.Paste" "F.Mask"))
)
"""


def strokes(text, side="F"):
    return [n for k, _s, _e, n in lands.items(text) if k != "pad" and lands.layer(n) in lands.SILK[side]
            and not lands.filled(n)]


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


class Geometry(unittest.TestCase):
    def test_clear_line_is_kept_whole(self):
        self.assertEqual(silkgeom.line_keep((0, 1), (2, 1), 0.15, [(0, 0, 1, 0.5)], 0.15, 0.15), [((0, 1), (2, 1))])

    def test_line_is_cut_around_a_pad(self):
        pieces = silkgeom.line_keep((-2, 0), (2, 0), 0.15, [(-0.25, -0.25, 0.25, 0.25)], 0.15, 0.15)
        self.assertEqual(len(pieces), 2)
        self.assertLessEqual(pieces[0][1][0], -0.25 - 0.225 + 1e-9)
        self.assertGreaterEqual(pieces[1][0][0], 0.25 + 0.225 - 1e-9)

    def test_line_is_cut_around_a_via_land(self):
        pieces = silkgeom.line_keep((-2, 0), (2, 0), 0.15, [(0, 0, 0.2)], 0.15, 0.15)
        self.assertAlmostEqual(pieces[0][1][0], -0.425, places=2)
        self.assertAlmostEqual(pieces[1][0][0], 0.425, places=2)

    def test_line_stays_inside_the_box(self):
        pieces = silkgeom.line_keep((-2, 0), (2, 0), 0.15, [], 0.15, 0.15, inside=(-1, -1, 1, 1))
        self.assertAlmostEqual(pieces[0][0][0], -0.925, places=2)
        self.assertAlmostEqual(pieces[0][1][0], 0.925, places=2)


class Lands(unittest.TestCase):
    def setUp(self):
        self.out = lands.normalise(LAND)

    def test_every_stroke_is_at_the_craft_width(self):
        self.assertTrue(lands.needs(LAND))
        self.assertFalse(lands.needs(self.out))

    def test_strokes_keep_clear_of_pads_and_inside_the_courtyard(self):
        its = lands.items(self.out)
        pads = [lands.pad_box(n) for k, _s, _e, n in its if k == "pad"]
        cy = lands.courtyard(its)
        for n in strokes(self.out):
            a, b = lands.xy(n, "start"), lands.xy(n, "end")
            h = lands.width(n) / 2
            for p in (a, b):
                self.assertTrue(cy[0] + h - 1e-9 <= p[0] <= cy[2] - h + 1e-9, p)
                self.assertTrue(cy[1] + h - 1e-9 <= p[1] <= cy[3] - h + 1e-9, p)
            self.assertEqual(silkgeom.line_keep(a, b, lands.width(n), pads, lands.CLEARANCE - 0.006, 0.0), [(a, b)])

    def test_cathode_bar_moves_in_and_still_marks_pin_1(self):
        bars = [n for n in strokes(self.out) if lands.xy(n, "start")[0] == lands.xy(n, "end")[0]]
        self.assertTrue(bars and all(abs(lands.xy(n, "start")[0] + 1.525) < 1e-6 for n in bars))

    def test_filled_marks_are_left_alone_and_the_result_is_stable(self):
        self.assertIn("(fill yes)", self.out)
        self.assertEqual(lands.normalise(self.out), self.out)


class Board(unittest.TestCase):
    def setUp(self):
        self.out = board.clip(read(TWO))

    def footprint(self, ref):
        for s, e in board.footprints(self.out):
            if '"%s"' % ref in self.out[s:e]:
                return self.out[s:e]
        raise AssertionError(ref)

    def test_a_via_under_a_turned_footprint_cuts_its_silk(self):
        # R1 at (10, 10) turned 90: its line y = -1 runs at board x = 9, over the via at (9, 10).
        r1 = self.footprint("R1")
        lines = strokes(r1)
        self.assertEqual(len(lines), 2)
        for n in lines:
            for p in (lands.xy(n, "start"), lands.xy(n, "end")):
                bx, by = board.to_board((10, 10, 90), *p)
                self.assertGreaterEqual(math.hypot(bx - 9, by - 10), 0.1 + 0.30 + 0.075 - 0.006)
                self.assertGreaterEqual(lands.width(n), lands.WIDTH)

    def test_a_via_on_the_other_side_leaves_silk_alone(self):
        # The via at (20, 11) reaches F.Cu and In1.Cu only: R2's back silk at y = -1 (board y = 9) keeps whole.
        self.assertEqual(len(strokes(self.footprint("R2"), "B")), 1)
        self.assertIn("(start -2 -1)", self.footprint("R2"))

    def test_stable(self):
        self.assertEqual(board.clip(self.out), self.out)


class Cli(unittest.TestCase):
    def test_check_write_check(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        p = os.path.join(d, "two.kicad_pcb")
        shutil.copy(TWO, p)
        self.assertEqual(silk.main([p, "--check"]), 1)
        self.assertEqual(read(p), read(TWO))
        self.assertEqual(silk.main([p]), 0)
        self.assertEqual(silk.main([p, "--check"]), 0)

    def test_usage(self):
        self.assertEqual(silk.main(["nothing.txt"]), 2)
        self.assertEqual(silk.main([]), 2)


if __name__ == "__main__":
    unittest.main()
