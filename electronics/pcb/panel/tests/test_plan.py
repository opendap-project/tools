"""odw pcb panel: the free spans for break tabs, the tabs, the panel's layout and its checks, without KiCad.

Run from electronics/pcb/panel: python3 -m unittest discover tests
"""
import os
import sys
import unittest

for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import plan  # noqa: E402

# a 40 x 60 board, corner radius 2: a connector flush with the bottom edge, an MLCC 1 mm inside the left edge at
# y 0 to 1, a resistor 0.3 mm inside the right edge at y 10 to 12, a chip well inside
FACTS = {"board": {"outline": [-20.0, -30.0, 20.0, 30.0], "corner_radius_mm": 2.0},
         "parts": [{"ref": "J1", "box": [-15.0, -30.0, 15.0, -20.0]},
                   {"ref": "C1", "box": [-19.0, 0.0, -18.0, 1.0]},
                   {"ref": "R1", "box": [18.0, 10.0, 19.7, 12.0]},
                   {"ref": "U1", "box": [-5.0, -5.0, 5.0, 5.0]},
                   {"ref": "H1", "box": [-19.5, 20.0, -17.5, 22.0]}]}
RULES = {"min_span_mm": 5.0, "mlcc_mm": 5.08, "part_mm": 0.5, "mlcc_prefixes": ["C"], "skip_prefixes": ["H"]}


class Spans(unittest.TestCase):
    def setUp(self):
        self.s = plan.tab_spans(FACTS, RULES)

    def test_the_mlcc_blocks_a_circle_of_5_08(self):
        """C1 lies 1.0 mm from the left edge: it blocks y 0 - sqrt(5.08^2 - 1) to 1 + that, -4.98 to 5.98."""
        self.assertEqual(self.s["left"], [[-28.0, -4.98], [5.98, 28.0]])

    def test_a_part_within_0_5_of_the_edge_blocks_its_own_length(self):
        self.assertEqual(self.s["right"], [[-28.0, 10.0], [12.0, 28.0]])

    def test_a_flush_connector_blocks_the_edge_and_short_spans_go(self):
        """J1 covers x -15 to 15 of the bottom: x -18 to -15 and 15 to 18 are under 5 mm."""
        self.assertEqual(self.s["bottom"], [])

    def test_holes_and_corners(self):
        """H1 is a mounting hole (skipped); the corners take the radius from each end."""
        self.assertEqual(self.s["top"], [[-18.0, 18.0]])


class Tabs(unittest.TestCase):
    def test_tabs_at_the_longest_spans(self):
        spans = {"left": [[-28.0, -4.98], [5.98, 28.0]], "right": [[-28.0, 10.0]], "top": [], "bottom": []}
        t = plan.choose_tabs(spans, {"left": 2, "right": 1}, width=3.0)
        self.assertEqual(t, [{"edge": "left", "at": -16.49, "width": 3.0}, {"edge": "left", "at": 16.99, "width": 3.0},
                             {"edge": "right", "at": -9.0, "width": 3.0}])

    def test_two_tabs_share_a_long_span(self):
        t = plan.choose_tabs({"left": [[-28.0, 28.0]]}, {"left": 2}, width=3.0)
        self.assertEqual([x["at"] for x in t], [-9.33, 9.33])

    def test_a_missing_span_fails(self):
        with self.assertRaises(ValueError):
            plan.choose_tabs({"bottom": []}, {"bottom": 1}, width=3.0)

    def test_a_tab_must_fit_its_span(self):
        with self.assertRaises(ValueError):
            plan.choose_tabs({"top": [[0.0, 2.0]]}, {"top": 1}, width=3.0)


CFG = {"boards": {"rows": 2, "cols": 1, "space_mm": 2.0},
       "rails": {"sides": "lr", "width_mm": 5.0},
       "max_mm": [250.0, 250.0]}


class Layout(unittest.TestCase):
    def setUp(self):
        self.p = plan.layout(FACTS, CFG)

    def test_size(self):
        """2 boards of 60 in a column with 2 between: 122 tall; 40 wide plus two 5 mm rails: 50."""
        self.assertEqual(self.p["size_mm"], [50.0, 122.0])

    def test_boards_are_centred_in_the_column(self):
        self.assertEqual(self.p["boards"], [[0.0, -31.0], [0.0, 31.0]])

    def test_rails(self):
        self.assertEqual(self.p["rails"], [[-25.0, -61.0, -20.0, 61.0], [20.0, -61.0, 25.0, 61.0]])

    def test_checks(self):
        rows = plan.checks(self.p, CFG, {"left": [[-28.0, 28.0]]}, [{"edge": "left", "at": 0.0, "width": 3.0}])
        self.assertEqual([r["verdict"] for r in rows], ["pass", "pass"])
        big = dict(CFG, max_mm=[40.0, 250.0])
        self.assertEqual(plan.checks(plan.layout(FACTS, big), big, {}, [])[0]["verdict"], "fail")


class Cli(unittest.TestCase):
    def test_the_probe_fixture_is_current(self):
        import panel
        fx = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "probe", "b-panel.toml")
        self.assertEqual(panel.main(["--check", fx]), 0)


if __name__ == "__main__":
    unittest.main()
