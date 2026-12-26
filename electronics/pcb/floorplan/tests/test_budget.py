"""odw pcb floorplan: zone geometry and the area budget, without KiCad.

Run from electronics/pcb/floorplan: python3 -m unittest discover tests
"""
import os
import sys
import unittest

for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import budget  # noqa: E402
import geometry  # noqa: E402

# a 20 x 10 board: zone A the left half on every layer, B the right half with a front-only strip
ZONES = {"A": [{"rect": [-10, -5, 0, 5]}],
         "B": [{"rect": [0, -5, 10, 0]}, {"rect": [0, 0, 10, 5], "layers": "front"}]}
CFG = {"outline": [20.0, 10.0], "zones": ZONES, "pocket": [-10, -5, 10, 3], "holes": [], "hole_keepout": 2.5,
       "budget": {"factor": 2.0, "factor_edge": 1.0, "passives": 10.0, "passive_share": {"A": 0.5, "B": 0.5},
                  "zones": {"A": [{"item": "chip", "refs": ["U1"], "class": "B"},
                                  {"item": "estimate", "area": 4.0, "class": "T"}],
                            "B": [{"item": "jack", "refs": ["J1"], "class": "E"},
                                  {"item": "pads", "group": "contacts", "class": "B"}]}},
       "groups": {"contacts": ["J21", "J22"]}}
COURTYARD = {"U1": 6.0, "J1": 3.0, "J21": 1.0, "J22": 1.5}


class Geometry(unittest.TestCase):
    def test_rect_area_and_overlap(self):
        self.assertEqual(geometry.rect_area((0, 0, 2, 3)), 6)
        self.assertEqual(geometry.rect_area((2, 0, 0, 3)), 0)
        self.assertEqual(geometry.overlap((0, 0, 2, 2), (1, 1, 3, 3)), 1)

    def test_zone_area_per_side(self):
        self.assertEqual(geometry.zone_area(ZONES["B"], "F", [], 2.5), 100)
        self.assertEqual(geometry.zone_area(ZONES["B"], "B", [], 2.5), 50)

    def test_holes_take_their_ring_out(self):
        self.assertEqual(geometry.zone_area(ZONES["A"], "F", [(-5, 0)], 2.5), 75)

    def test_back_split_under_the_pocket_and_band(self):
        self.assertEqual(geometry.back_split(ZONES["A"], [-10, -5, 10, 3]), (80, 20))


class Budget(unittest.TestCase):
    def test_zones_and_totals(self):
        res = budget.area_budget(CFG, COURTYARD)
        a = res["zones"]["A"]
        self.assertEqual(a["courtyard_mm2"], {"F": 5.0, "B": 6.0, "T": 4.0, "E": 0.0})
        self.assertEqual(a["board_need_mm2"], 30.0)
        self.assertEqual([r["source"] for r in a["items"]],
                         ["libs kicad/ courtyard", "estimate", "estimate, share est."])
        b = res["zones"]["B"]
        self.assertEqual(b["courtyard_mm2"]["B"], 2.5)
        self.assertEqual(b["band_need_mm2"], 3.0)          # the edge factor is 1.0
        self.assertEqual(res["total_need_mm2"], 30.0 + b["board_need_mm2"])
        self.assertEqual(res["board_both_sides_mm2"], 400.0)

    def test_an_unknown_reference_is_an_error(self):
        with self.assertRaises(budget.BudgetError):
            budget.area_budget(CFG, {"U1": 6.0})


if __name__ == "__main__":
    unittest.main()
