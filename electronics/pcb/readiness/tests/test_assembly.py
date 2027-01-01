"""The prototype assembly checks (assembly.py) on synthetic footprints, a synthetic house and synthetic facts."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import assembly  # noqa: E402
import kicadfp  # noqa: E402

HOUSE = {
    "schema": assembly.HOUSE_SCHEMA, "name": "Fab", "processes": ["smt", "tht", "press-fit"],
    "chip_min_mm": [0.4, 0.2], "fine_pitch_min_mm": 0.3, "bga_pitch_min_mm": 0.4,
    "accepts": ["reel", "cut-tape", "tray", "bulk"], "feeders": ["reel", "cut-tape"],
    "msl_handled_max": "3", "reflow_peak_min_c": 250, "reflow_passes": 2,
    "second_side": {"max_mg_per_mm2": 46.5, "cite": "rule"},
    "flex": {"published": False, "bga_pitch_min_mm": 0.5, "cite": "ask"},
}


def fp(pads, fab="(fp_rect (start -1 -1) (end 1 1) (layer \"F.Fab\"))"):
    body = "\n".join(f'(pad "{n}" {t} {s} (at {x} {y}) (size {w} {h}) (layers "F.Cu"))' for n, t, s, x, y, w, h in pads)
    return kicadfp.footprint_geometry(f'(footprint "X" {fab}\n{body})')


def line(fp_name="QFN", mpn="ACME-1", sides=("F",)):
    return {"fp": fp_name, "mpn": mpn, "parts": [{"ref": f"U{i}", "side": s} for i, s in enumerate(sides)]}


QFN = fp([("1", "smd", "rect", -0.5, -0.5, 0.2, 0.3), ("2", "smd", "rect", 0, -0.5, 0.2, 0.3),
          ("3", "smd", "rect", 0.5, -0.5, 0.2, 0.3), ("EP", "smd", "rect", 0, 0.3, 1, 0.8),
          ("EP", "thru_hole", "circle", 0, 0.3, 0.3, 0.3), ("", "smd", "rect", 0, 0.3, 0.4, 0.4)])
CHIP = fp([("1", "smd", "roundrect", -0.25, 0, 0.3, 0.3), ("2", "smd", "roundrect", 0.25, 0, 0.3, 0.3),
           ("", "smd", "rect", -0.25, 0, 0.2, 0.2)], fab='(fp_rect (start -0.3 -0.15) (end 0.3 0.15) (layer "F.Fab"))')


class Placeable(unittest.TestCase):
    def test_qfn_pitch_ignores_paste_pads_and_ep_vias(self):
        state, why = assembly.placeable(line(), QFN, HOUSE)
        self.assertEqual(state, "pass", why)
        self.assertIn("0.50 mm", why)

    def test_fine_pitch_below_house_fails(self):
        tight = fp([("1", "smd", "rect", 0, 0, 0.1, 0.3), ("2", "smd", "rect", 0.2, 0, 0.1, 0.3)])
        self.assertEqual(assembly.placeable(line("SON"), tight, HOUSE)[0], "fail")

    def test_chip_below_smallest_fails_and_above_passes(self):
        self.assertEqual(assembly.placeable(line("C_0201"), CHIP, HOUSE)[0], "pass")
        small = fp([("1", "smd", "rect", -0.1, 0, 0.1, 0.1), ("2", "smd", "rect", 0.1, 0, 0.1, 0.1)],
                   fab='(fp_rect (start -0.15 -0.075) (end 0.15 0.075) (layer "F.Fab"))')
        self.assertEqual(assembly.placeable(line("C_008004"), small, HOUSE)[0], "fail")

    def test_through_hole_is_conditional_or_fail(self):
        tht = fp([("1", "thru_hole", "circle", 0, 0, 1.5, 1.5), ("2", "thru_hole", "circle", 2.54, 0, 1.5, 1.5)])
        self.assertEqual(assembly.placeable(line("Jack"), tht, HOUSE)[0], "warning")
        self.assertEqual(assembly.placeable(line("Jack"), tht, {**HOUSE, "processes": ["smt"]})[0], "fail")

    def test_bga_pitch_against_rigid_and_flex(self):
        bga = fp([("A1", "smd", "circle", 0, 0, 0.25, 0.25), ("A2", "smd", "circle", 0.4, 0, 0.25, 0.25)])
        self.assertEqual(assembly.placeable(line("DSBGA-4"), bga, HOUSE)[0], "pass")
        self.assertEqual(assembly.placeable(line("DSBGA-4"), bga, HOUSE, "flex")[0], "fail")

    def test_flex_limits_unpublished_is_conditional(self):
        state, why = assembly.placeable(line(), QFN, HOUSE, "flex")
        self.assertEqual(state, "warning")
        self.assertIn("not published", why)

    def test_no_pads_is_na(self):
        self.assertEqual(assembly.placeable(line("Hole"), fp([("", "np_thru_hole", "circle", 0, 0, 2, 2)]), HOUSE)[0], "n/a")

    def test_missing_footprint_is_unverified(self):
        self.assertEqual(assembly.placeable(line(), None, HOUSE)[0], "unverified")


FACTS = [
    {"mpns": ["ACME-1"], "process": "reflow", "packaging": ["reel"], "msl": "3", "reflow_peak_c": 260,
     "reflow_cycles": 3, "mass_g": 0.02, "source": "DS A"},
    {"mpns": ["ACME-*"], "process": "press-fit", "source": "family"},
    {"mpns": ["HOT-1"], "process": "reflow", "packaging": "bulk", "msl": "5a", "reflow_peak_c": 245,
     "reflow_cycles": 1, "mass_g": 1.0, "source": "DS H"},
    {"mpns": ["ODD-1"], "process": "hand", "packaging": ["tube"], "msl": "1", "reflow_peak_c": 260,
     "unverified": ["mass_g"], "source": "DS O"},
]


class Facts(unittest.TestCase):
    def test_exact_mpn_before_pattern(self):
        self.assertEqual(assembly.facts_for(line(mpn="ACME-1"), FACTS)["source"], "DS A")
        self.assertEqual(assembly.facts_for(line(mpn="ACME-2"), FACTS)["source"], "family")
        self.assertIsNone(assembly.facts_for(line(mpn="NONE"), FACTS))

    def test_process(self):
        f = {x["source"]: x for x in FACTS}
        self.assertEqual(assembly.process(line(), f["DS A"], HOUSE)[0], "pass")
        self.assertEqual(assembly.process(line(), f["family"], HOUSE)[0], "warning")
        self.assertEqual(assembly.process(line(), f["family"], {**HOUSE, "processes": ["smt"]})[0], "fail")
        self.assertEqual(assembly.process(line(), f["DS O"], HOUSE)[0], "fail")
        self.assertEqual(assembly.process(line(), None, HOUSE)[0], "unverified")

    def test_packaging(self):
        f = {x["source"]: x for x in FACTS}
        self.assertEqual(assembly.packaging(line(), f["DS A"], HOUSE)[0], "pass")
        self.assertEqual(assembly.packaging(line(), f["DS H"], HOUSE)[0], "warning")
        self.assertEqual(assembly.packaging(line(), f["DS O"], HOUSE)[0], "fail")
        self.assertEqual(assembly.packaging(line(), None, HOUSE)[0], "unverified")

    def test_msl(self):
        f = {x["source"]: x for x in FACTS}
        self.assertEqual(assembly.msl(line(), f["DS A"], HOUSE)[0], "pass")
        self.assertEqual(assembly.msl(line(), f["DS H"], HOUSE)[0], "warning")
        self.assertEqual(assembly.msl(line(), {"msl": "7"}, HOUSE)[0], "unverified")

    def test_reflow_peak_and_cycles(self):
        f = {x["source"]: x for x in FACTS}
        self.assertEqual(assembly.reflow(line(), f["DS A"], HOUSE)[0], "pass")
        self.assertEqual(assembly.reflow(line(), f["DS H"], HOUSE)[0], "fail")
        no_cycles = {k: v for k, v in f["DS A"].items() if k != "reflow_cycles"}
        self.assertEqual(assembly.reflow(line(), no_cycles, HOUSE)[0], "warning")
        self.assertEqual(assembly.reflow(line(), {**f["DS A"], "reflow_cycles": 1}, HOUSE, 1)[0], "pass")
        self.assertEqual(assembly.reflow(line(), {**f["DS A"], "reflow_cycles": 1}, HOUSE, 2)[0], "fail")
        self.assertEqual(assembly.reflow(line(), f["DS O"], HOUSE)[0], "n/a")  # hand soldered
        self.assertEqual(assembly.reflow(line(), f["family"], HOUSE)[0], "n/a")


class Window(unittest.TestCase):
    def test_lowest_stated_maximum_sets_the_ceiling(self):
        lines = [line(mpn="ACME-1"), line(mpn="HOT-1"), line(mpn="NONE")]
        w = assembly.profile_window(lines, FACTS, HOUSE)
        self.assertEqual((w["max_c"], w["set_by"], w["open"]), (245, "HOT-1", False))
        w = assembly.profile_window(lines[:1], FACTS, HOUSE)
        self.assertEqual((w["max_c"], w["open"]), (260, True))
        self.assertIsNone(assembly.profile_window([line(mpn="NONE")], FACTS, HOUSE))


class SecondSide(unittest.TestCase):
    def test_light_part_passes_heavy_part_is_conditional(self):
        f = {x["source"]: x for x in FACTS}
        self.assertEqual(assembly.second_side(line(sides=("B",)), QFN, f["DS A"], HOUSE)[0], "pass")
        self.assertEqual(assembly.second_side(line(sides=("B",)), QFN, f["DS H"], HOUSE)[0], "warning")

    def test_other_side_single_sided_and_missing_mass(self):
        self.assertEqual(assembly.second_side(line(sides=("F",)), QFN, None, HOUSE)[0], "n/a")
        self.assertEqual(assembly.second_side(line(sides=("B",)), QFN, None, HOUSE, "B", ("B",))[0], "n/a")
        self.assertEqual(assembly.second_side(line(sides=("B",)), QFN, None, HOUSE)[0], "unverified")

    def test_a_part_the_bound_does_not_fit_stays_unverified_with_its_reason(self):
        f = {"mpns": ["X"], "source": "DS", "unverified": ["mass_g"], "no_mass_bound": "cavity package"}
        env = {"U0": {"box": [0.0, 0.0, 10.0, 10.0], "height": 5.0, "side": "back"}}
        state, why = assembly.second_side(line(sides=("B",)), QFN, f, HOUSE, envelopes=env, density=8.96)
        self.assertEqual(state, "unverified")
        self.assertIn("bound not applicable (cavity package)", why)
        self.assertIn("mass not published", why)

    def test_an_envelope_bounds_an_unpublished_mass(self):
        f = {"mpns": ["X"], "source": "DS", "unverified": ["mass_g"]}
        env = {"U0": {"box": [0.0, 0.0, 1.0, 1.0], "height": 0.5, "side": "back"}}
        state, why = assembly.second_side(line(sides=("B",)), QFN, f, HOUSE, envelopes=env, density=8.96)
        self.assertEqual(state, "pass")
        self.assertIn("bound", why)
        self.assertIn("17.9 mg", why)                     # the QFN's fab body 2 x 2 mm x 0.5 mm x 8.96 g/cm3
        env["U0"] = {"box": [0.0, 0.0, 3.0, 3.0], "height": 3.0, "side": "back"}
        state, why = assembly.second_side(line(sides=("B",)), QFN, None, HOUSE, envelopes=env, density=8.96)
        self.assertEqual(state, "warning")                # 107.5 mg on 1.05 mm2: over the limit, needs the real mass
        self.assertIn("bound", why)

    def test_the_plan_box_is_the_fab_body_joined_with_the_pads(self):
        env = {"U0": {"box": [0.0, 0.0, 9.0, 9.0], "height": 1.0, "side": "back"}}
        geo = {"body": [-0.9, -0.7, 0.9, 0.7], "body_from": "F.Fab", "pad_box": [-1.3, -0.25, 1.3, 0.25]}
        g, ref, dims = assembly.mass_bound(line(sides=("B",)), env, "B", 8.96, geo)
        self.assertEqual((ref, tuple(round(v, 3) for v in dims)), ("U0", (2.6, 1.4, 1.0)))
        geo["body_from"] = "F.CrtYd"
        self.assertEqual(round(assembly.mass_bound(line(sides=("B",)), env, "B", 8.96, geo)[2][0], 3), 9.0)

    def test_a_height_only_envelope_takes_the_courtyard_and_pads(self):
        env = {"U0": {"box": None, "height": 1.0, "side": "back"}}
        geo = {"body": [-1.0, -1.0, 1.0, 1.0], "body_from": "F.CrtYd", "pad_box": [-1.3, -0.25, 1.3, 0.25]}
        g, ref, dims = assembly.mass_bound(line(sides=("B",)), env, "B", 8.96, geo)
        self.assertEqual(tuple(round(v, 3) for v in dims), (2.6, 2.0, 1.0))
        self.assertIsNone(assembly.mass_bound(line(sides=("B",)), env, "B", 8.96, None))

    def test_a_published_mass_wins_over_the_bound(self):
        f = {"mpns": ["X"], "mass_g": 0.0001}
        env = {"U0": {"box": [0.0, 0.0, 3.0, 3.0], "height": 1.0, "side": "back"}}
        self.assertEqual(assembly.second_side(line(sides=("B",)), QFN, f, HOUSE, envelopes=env)[0], "pass")

    def test_the_bound_needs_every_hanging_part_s_envelope(self):
        env = {"U0": {"box": [0.0, 0.0, 1.0, 1.0], "height": 0.5, "side": "back"}}
        self.assertEqual(assembly.second_side(line(sides=("B", "B")), QFN, None, HOUSE, envelopes=env)[0],
                         "unverified")

    def test_a_mass_not_published_cites_the_documents_read(self):
        f = {"mpns": ["X"], "source": "DS rev 1, read in full", "unverified": ["mass_g"]}
        state, why = assembly.second_side(line(sides=("B",)), QFN, f, HOUSE)
        self.assertEqual(state, "unverified")
        self.assertIn("not published", why)
        self.assertIn("DS rev 1, read in full", why)

    def test_pad_area_counts_numbered_solderable_pads(self):
        # 3 × 0.06 + EP 0.8 + the EP via circle π/4 × 0.09; the unnumbered paste pad is not counted
        self.assertAlmostEqual(assembly.pad_area(QFN), 0.18 + 0.8 + 0.785398 * 0.09, places=5)


if __name__ == "__main__":
    unittest.main()
