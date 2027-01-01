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


class Pocket(unittest.TestCase):
    """A step pocket is a rectangle: what lies inside prints at the step's thickness, the keep-out is checked only at
    its boundary (K to the apertures inside and outside), and an aperture across the boundary cannot print."""

    def setUp(self):
        self.rows = stencil.apertures(BOARD)

    def test_parse(self):
        self.assertEqual(step.parse_pocket("F:9,9,11,11"), {"side": "F", "rect": (9.0, 9.0, 11.0, 11.0), "refs": []})
        self.assertEqual(step.parse_pocket("auto:U1,U2"), {"side": None, "rect": None, "refs": ["U1", "U2"]})
        for bad in ("9,9,11,11", "F:11,9,9,11", "auto:", "X:1,1,2,2"):
            with self.assertRaises(ValueError):
                step.parse_pocket(bad)

    def test_manual_pocket(self):
        res = step.check_pocket(self.rows, {"side": "F", "rect": (9.0, 9.0, 11.0, 11.0)}, 0.3)
        self.assertEqual(res["inside"], [("U1", "A1"), ("U1", "B2")])
        self.assertAlmostEqual(res["inner_clearance"], 0.375)
        near = {(e["ref"], e["pad"]): e for e in res["issues"]}
        self.assertAlmostEqual(near[("C1", "1")]["gap"], 0.2)
        self.assertEqual(near[("C1", "1")]["result"], "fail")
        self.assertAlmostEqual(near[("C3", "2")]["gap"], 0.1)
        self.assertNotIn(("C4", "1"), near)     # the other side

    def test_straddling_aperture_fails(self):
        res = step.check_pocket(self.rows, {"side": "F", "rect": (9.0, 9.0, 11.5, 11.0)}, 0.1)
        e = [e for e in res["issues"] if (e["ref"], e["pad"]) == ("C1", "1")][0]
        self.assertEqual((e["where"], e["result"]), ("straddles", "fail"))

    def test_inner_clearance_under_k_fails(self):
        res = step.check_pocket(self.rows, {"side": "F", "rect": (9.2, 9.2, 10.8, 10.8)}, 0.3)
        self.assertTrue(any(e["where"] == "inside" and e["result"] == "fail" for e in res["issues"]))

    def test_auto_grows_until_the_boundary_clears_k(self):
        p = step.auto_pocket(self.rows, ["U1"], 0.72)
        self.assertEqual(p["side"], "F")
        x0, y0, x1, y1 = p["rect"]
        self.assertAlmostEqual(x0, 10.0 - 0.625 - 0.72)
        self.assertAlmostEqual(x1, 14.8 + 0.72)          # C1 then C2 pulled in, one pad at a time
        self.assertAlmostEqual(y1, 12.7 + 0.72)          # both C3 pads
        res = step.check_pocket(self.rows, p, 0.72)
        self.assertEqual(res["issues"], [])
        self.assertEqual(sorted({r for r, _ in res["inside"]}), ["C1", "C2", "C3", "U1"])

    def test_auto_pockets_always_clear_k_inside_and_out(self):
        for k in (0.05, 0.2, 0.3, 0.45, 0.72, 1.08):
            for refs in (["U1"], ["C2"], ["C3"], ["C1", "C3"]):
                p = step.auto_pocket(self.rows, refs, k)
                self.assertEqual(step.check_pocket(self.rows, p, k)["issues"], [], (k, refs))

    def test_auto_without_neighbours_is_the_part_grown_by_k(self):
        p = step.auto_pocket(self.rows, ["U1"], 0.1)
        self.assertEqual(tuple(round(v, 4) for v in p["rect"]), (9.275, 9.275, 10.725, 10.725))

    def test_land_between_pockets(self):
        a = {"spec": "a", "side": "F", "rect": (0.0, 0.0, 2.0, 2.0)}
        b = {"spec": "b", "side": "F", "rect": (2.5, 0.0, 4.0, 2.0)}
        c = {"spec": "c", "side": "F", "rect": (1.0, 1.0, 3.0, 3.0)}
        d = {"spec": "d", "side": "B", "rect": (1.0, 1.0, 3.0, 3.0)}
        lands = {(e["a"], e["b"]): e for e in step.lands([a, b, c, d], 0.72)}
        self.assertEqual((lands[("a", "b")]["land"], lands[("a", "b")]["result"]), (0.5, "warn"))
        self.assertEqual(lands[("a", "c")]["result"], "merge")
        self.assertNotIn(("a", "d"), lands)                       # other side
        self.assertEqual(step.lands([a, b], 0.4), [])              # 0.5 >= K

    def test_cli_pocket(self):
        args = [BOARD, "--thickness", "0.10", "--step-thickness", "0.08"]
        self.assertEqual(stencil.main(args + ["--pocket", "auto:U1"]), 0)
        self.assertEqual(stencil.main(args + ["--pocket", "F:9,9,11,11", "--keepout", "0.3"]), 1)


if __name__ == "__main__":
    unittest.main()
