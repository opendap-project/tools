"""CRAFT-203's geometry (support.py, pure Python): a part's courtyard, as far as the board reaches, inside one
stiffener; a point on a stiffener's edge counts as inside."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import support  # noqa: E402

SQUARE = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]


class Support(unittest.TestCase):
    def test_a_courtyard_on_the_stiffener_edge_is_inside(self):
        self.assertTrue(support.supported((0.0, 2.0, 3.0, 5.0), [SQUARE], None))

    def test_a_courtyard_past_the_stiffener_is_not(self):
        self.assertFalse(support.supported((-0.1, 2.0, 3.0, 5.0), [SQUARE], None))

    def test_only_the_part_of_the_courtyard_on_the_board_counts(self):
        # the board's corner is cut at 45 degrees; the stiffener follows it; the courtyard's corner passes it
        board = [(1.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0), (0.0, 1.0)]
        stiff = list(board)
        self.assertTrue(support.supported((0.0, 0.0, 3.0, 3.0), [stiff], board))
        self.assertFalse(support.supported((0.0, 0.0, 3.0, 3.0), [stiff], None))

    def test_one_stiffener_must_hold_the_whole_courtyard(self):
        halves = [[(0.0, 0.0), (5.0, 0.0), (5.0, 10.0), (0.0, 10.0)],
                  [(5.0, 0.0), (10.0, 0.0), (10.0, 10.0), (5.0, 10.0)]]
        self.assertFalse(support.supported((4.0, 4.0, 6.0, 6.0), halves, None))

    def test_the_drawn_line_is_the_courtyard(self):
        # KiCad's courtyard box includes half the line width; the courtyard is the line itself
        self.assertEqual(support.drawn((0.975, 1.975, 3.025, 4.025), 0.05), (1.0, 2.0, 3.0, 4.0))

    def test_clip_a_concave_board_to_a_box(self):
        board = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (6.0, 10.0), (6.0, 4.0), (4.0, 4.0), (4.0, 10.0),
                 (0.0, 10.0)]
        got = support.clip(board, (0.0, 0.0, 10.0, 3.0))
        self.assertEqual(sorted(set(got)), [(0.0, 0.0), (0.0, 3.0), (10.0, 0.0), (10.0, 3.0)])


if __name__ == "__main__":
    unittest.main()
