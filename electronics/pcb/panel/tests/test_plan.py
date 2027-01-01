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


class Rejected(unittest.TestCase):
    def test_every_stretch_without_a_span_says_why(self):
        r = plan.rejected(FACTS, RULES)
        self.assertEqual(r["bottom"], [{"from": -20.0, "to": -18.0, "why": "corner radius"},
                                       {"from": -18.0, "to": -15.0, "why": "free, 3.00 mm < 5 mm"},
                                       {"from": -15.0, "to": 15.0, "why": "J1 within 0.5 mm of the edge"},
                                       {"from": 15.0, "to": 18.0, "why": "free, 3.00 mm < 5 mm"},
                                       {"from": 18.0, "to": 20.0, "why": "corner radius"}])
        self.assertIn({"from": -4.98, "to": 5.98, "why": "C1 within 5.08 mm of a tab (MLCC)"}, r["left"])


class Support(unittest.TestCase):
    def test_the_longest_stretch_of_outline_between_tabs(self):
        """40 x 60 board: tabs at left y 0 and right y 0; around the outline they are 30 + 40 + 30 = 100 apart."""
        tabs = [{"edge": "left", "at": 0.0, "width": 3.0}, {"edge": "right", "at": 0.0, "width": 3.0}]
        s = plan.support(FACTS, tabs)
        self.assertEqual(s["max_gap_mm"], 100.0)

    def test_one_tab_leaves_the_whole_outline(self):
        self.assertEqual(plan.support(FACTS, [{"edge": "top", "at": 0.0, "width": 3.0}])["max_gap_mm"], 200.0)


class Tabs(unittest.TestCase):
    def test_one_tab_fits_a_span_as_long_as_it(self):
        self.assertEqual(plan.choose_tabs({"top": [[0.0, 5.0]]}, {"top": 1}, width=5.0)[0]["at"], 2.5)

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
        """2 boards of 60 in a column with 2 between: 122 tall; 40 wide plus two 5 mm rails 2 mm off: 54."""
        self.assertEqual(self.p["size_mm"], [54.0, 122.0])

    def test_boards_are_centred_in_the_column(self):
        self.assertEqual(self.p["boards"], [[0.0, -31.0], [0.0, 31.0]])

    def test_rails(self):
        self.assertEqual(self.p["rails"], [[-27.0, -61.0, -22.0, 61.0], [22.0, -61.0, 27.0, 61.0]])

    def test_checks(self):
        rows = plan.checks(self.p, CFG, {"left": [[-28.0, 28.0]]}, [{"edge": "left", "at": 0.0, "width": 3.0}])
        self.assertEqual([r["verdict"] for r in rows], ["pass", "pass"])
        big = dict(CFG, max_mm=[40.0, 250.0])
        self.assertEqual(plan.checks(plan.layout(FACTS, big), big, {}, [])[0]["verdict"], "fail")


class BreakTabAreas(unittest.TestCase):
    def test_the_tab_grown_into_the_board(self):
        """A 2 mm tab at y 0 on the left edge (x -20), grown by 1: from y -2 to 2 on the edge, 1 deep at the tab."""
        a = plan.break_tab_areas(FACTS, [{"edge": "left", "at": 0.0, "width": 2.0}], 1.0, steps=2)[0]
        self.assertEqual(a["edge"], "left")
        pts = a["polygon"]
        self.assertEqual(pts[0], [-20.0, -2.0])
        self.assertEqual(pts[1], [-20.0, 2.0])
        self.assertIn([-19.0, 1.0], pts)
        self.assertIn([-19.0, -1.0], pts)
        self.assertEqual(len(pts), 2 + 2 + 2)  # the edge, then each quarter disc without its edge point
        self.assertTrue(all(-20.0 <= x <= -19.0 for x, _ in pts))

    def test_the_other_edges_grow_inward(self):
        tabs = [{"edge": e, "at": 0.0, "width": 2.0} for e in ("right", "top", "bottom")]
        r, t, b = [a["polygon"] for a in plan.break_tab_areas(FACTS, tabs, 1.0, steps=2)]
        self.assertTrue(all(19.0 <= x <= 20.0 for x, _ in r))
        self.assertTrue(all(29.0 <= y <= 30.0 for _, y in t))
        self.assertTrue(all(-30.0 <= y <= -29.0 for _, y in b))


CLASSES = [{"name": "SE50-L1", "type": "se", "layer": "L1", "reference": ["L2"], "width_um": 188.0},
           {"name": "D90-L4", "type": "diff", "layer": "L4", "reference": ["L3", "L5"], "width_um": 95.5, "gap_um": 150},
           {"name": "RF50-L1", "type": "se", "layer": "L1", "reference": ["L3"], "width_um": 391.0, "cutout_um": 1600,
            "coplanar_gap_um": 600}]
COUPONS = {"classes": ["SE50-L1", "D90-L4", "RF50-L1"], "length_mm": 40.0, "end_mm": 1.5, "gap_mm": 1.0,
           "keep_mm": 7.0, "pitch_mm": 1.0}


class Coupons(unittest.TestCase):
    def test_layers_by_copper_count(self):
        self.assertEqual([plan.kicad_layer(n, 8) for n in ("L1", "L2", "L7", "L8")], ["F.Cu", "In1.Cu", "In6.Cu", "B.Cu"])

    def test_geometry_from_the_stackup_class(self):
        g = [plan.coupon_geometry(c, 8) for c in CLASSES]
        self.assertEqual(g[0], {"name": "SE50-L1", "diff": False, "layer": "F.Cu", "refs": ["In1.Cu"], "cut": [],
                                "width_mm": 0.188, "gap_mm": 0.0, "cutout_mm": 0.0, "coplanar_mm": 0.0})
        self.assertEqual((g[1]["diff"], g[1]["layer"], g[1]["refs"], g[1]["gap_mm"]), (True, "In3.Cu", ["In2.Cu", "In4.Cu"], 0.15))
        self.assertEqual((g[2]["refs"], g[2]["cut"], g[2]["cutout_mm"], g[2]["coplanar_mm"]), (["In2.Cu"], ["In1.Cu"], 1.6, 0.6))

    def test_a_layer_between_without_a_cutout_fails(self):
        with self.assertRaises(ValueError):
            plan.coupon_geometry({"name": "X", "type": "se", "layer": "L1", "reference": ["L3"], "width_um": 100}, 8)

    def test_coupons_fill_the_left_rail_then_the_right(self):
        """Rails 122 long, 7 kept at each end: 108 each; a coupon takes 40 + 2 x 1.5 = 43, one more mm apart."""
        lay = plan.layout(FACTS, CFG)
        c = plan.place_coupons(lay, dict(CFG, coupons=COUPONS), [plan.coupon_geometry(x, 8) for x in CLASSES])
        self.assertEqual([(x["name"], x["rail"], x["x"], x["y0"], x["y1"]) for x in c["placed"]],
                         [("SE50-L1", 0, -24.5, 12.5, 52.5), ("D90-L4", 0, -24.5, -31.5, 8.5),
                          ("RF50-L1", 1, 24.5, 12.5, 52.5)])
        self.assertEqual(c["check"]["verdict"], "pass")

    def test_coupons_that_do_not_fit_fail(self):
        lay = plan.layout(FACTS, CFG)
        c = plan.place_coupons(lay, dict(CFG, coupons=dict(COUPONS, length_mm=80.0)),
                               [plan.coupon_geometry(x, 8) for x in CLASSES])
        self.assertEqual((len(c["placed"]), c["check"]["verdict"]), (2, "fail"))


class Landing(unittest.TestCase):
    def test_a_tab_between_boards_lands_on_a_span_of_the_facing_edge(self):
        """Two boards in a column: a top tab joins the board above at its bottom edge."""
        spans = {"top": [[10.0, 18.0]], "bottom": [[-5.0, 5.0]], "left": [[-28.0, 28.0]]}
        ok = [{"edge": "top", "at": 0.0, "width": 3.0}]
        bad = [{"edge": "top", "at": 14.0, "width": 3.0}]
        self.assertEqual(plan.landing(ok, spans, CFG)["verdict"], "pass")
        row = plan.landing(bad, spans, CFG)
        self.assertEqual(row["verdict"], "fail")
        self.assertIn("top 14.00", row["value"])

    def test_a_tab_towards_the_rail_always_lands(self):
        self.assertEqual(plan.landing([{"edge": "left", "at": 0.0, "width": 3.0}], {}, CFG)["verdict"], "pass")

    def test_a_tab_with_nothing_to_join_fails(self):
        one = dict(CFG, boards={"rows": 1, "cols": 1, "space_mm": 2.0})
        self.assertEqual(plan.landing([{"edge": "top", "at": 0.0, "width": 3.0}], {"bottom": [[-9.0, 9.0]]}, one)
                         ["verdict"], "fail")


class Coverage(unittest.TestCase):
    def test_every_class_has_a_coupon_or_a_reason(self):
        r = plan.coverage(["A", "B", "C"], ["A"], {"B": "mirrors A"})
        self.assertEqual(r["omitted"], [{"class": "B", "why": "mirrors A"}])
        self.assertEqual((r["check"]["value"], r["check"]["verdict"]), ("C without a coupon or a reason", "fail"))
        self.assertEqual(plan.coverage(["A", "B"], ["A"], {"B": "x"})["check"]["verdict"], "pass")

    def test_an_omitted_class_must_exist(self):
        with self.assertRaises(ValueError):
            plan.coverage(["A"], ["A"], {"Z": "x"})


class Cli(unittest.TestCase):
    def test_a_support_rule_given_as_a_recommendation_warns(self):
        import panel
        fx = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "probe", "b-panel.toml")
        cfg = panel.load(fx)
        cfg["rules"].update(tab_pitch_max_mm=50.0, tab_pitch_level="warn")
        row = [c for c in panel.compute(cfg)["checks"] if c["check"] == "outline between neighbouring tabs"][0]
        self.assertEqual(row["verdict"], "warn")

    def test_the_probe_fixture_is_current(self):
        import panel
        fx = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "probe", "b-panel.toml")
        self.assertEqual(panel.main(["--check", fx]), 0)

    def test_the_matrix_names_its_configuration(self):
        import panel
        fx = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "probe", "b-panel.toml")
        cfg = panel.load(fx)
        self.assertIn("from b-panel.toml:", panel.report(cfg, panel.compute(cfg)).splitlines()[0])

    def test_a_name_with_a_path_is_refused(self):
        import panel
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "probe", "b-panel.toml")
            bad = os.path.join(d, "p.toml")
            with open(src) as fh, open(bad, "w") as out:
                out.write(fh.read().replace('name = "b-panel"', 'name = "../b-panel"'))
            with self.assertRaises(ValueError):
                panel.load(bad)


if __name__ == "__main__":
    unittest.main()
