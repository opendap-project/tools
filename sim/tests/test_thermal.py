"""The steady-state thermal network (thermal.py) against hand-computed fixtures:
python3 -m unittest discover tests (from sim/)."""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import thermal  # noqa: E402


class Linear(unittest.TestCase):
    def test_two_resistors_in_series(self):
        """1 W through 2 K/W then 3 K/W to a 25 C boundary: 30 C and 27 C."""
        net = {"nodes": [{"id": "a"}, {"id": "b"}, {"id": "amb", "fixed_c": 25.0}],
               "links": [{"a": "a", "b": "b", "kind": "conductance", "g_w_k": 1 / 3.0},
                         {"a": "b", "b": "amb", "kind": "conductance", "g_w_k": 0.5}],
               "sources": [{"node": "a", "w": 1.0}]}
        t = thermal.solve(net)["t_c"]
        self.assertAlmostEqual(t["a"], 30.0, places=6)
        self.assertAlmostEqual(t["b"], 27.0, places=6)

    def test_parallel_paths_split_the_heat(self):
        net = {"nodes": [{"id": "a"}, {"id": "amb", "fixed_c": 0.0}],
               "links": [{"a": "a", "b": "amb", "kind": "conductance", "g_w_k": 1.0, "id": "p1"},
                         {"a": "a", "b": "amb", "kind": "conductance", "g_w_k": 3.0, "id": "p2"}],
               "sources": [{"node": "a", "w": 4.0}]}
        r = thermal.solve(net)
        self.assertAlmostEqual(r["t_c"]["a"], 1.0, places=9)
        self.assertAlmostEqual(r["q_w"]["p2"], 3.0, places=9)

    def test_slab_conduction(self):
        """k 0.2, 1e-3 m2, 2 mm: G = 0.1 W/K."""
        g = thermal.link_g({"kind": "slab", "k_w_mk": 0.2, "area_m2": 1e-3, "thickness_m": 2e-3}, 30, 20)
        self.assertAlmostEqual(g, 0.1, places=12)

    def test_energy_balance(self):
        net = {"nodes": [{"id": "a"}, {"id": "b"}, {"id": "amb", "fixed_c": 20.0}],
               "links": [{"a": "a", "b": "b", "kind": "conductance", "g_w_k": 0.7},
                         {"a": "a", "b": "amb", "kind": "surface", "area_m2": 0.01, "orientation": "vertical",
                          "length_m": 0.1, "emissivity": 0.9},
                         {"a": "b", "b": "amb", "kind": "surface", "area_m2": 0.005, "orientation": "up",
                          "length_m": 0.05, "emissivity": 0.9}],
               "sources": [{"node": "a", "w": 2.0}, {"node": "b", "w": 1.0}]}
        r = thermal.solve(net)
        out = sum(q for lid, q in r["q_w"].items() if lid in ("link-2", "link-3"))
        self.assertAlmostEqual(out, 3.0, places=5)


class PowerFor(unittest.TestCase):
    def test_linear_limit_by_hand(self):
        """2 K/W to 25 C, limit 45 C: 10 W, so a factor of 5 on a 2 W source."""
        net = {"nodes": [{"id": "a"}, {"id": "amb", "fixed_c": 25.0}],
               "links": [{"a": "a", "b": "amb", "kind": "conductance", "g_w_k": 0.5}],
               "sources": [{"node": "a", "w": 2.0}]}
        f, r = thermal.power_for(net, "a", 45.0)
        self.assertAlmostEqual(f, 5.0, places=3)
        self.assertLessEqual(r["t_c"]["a"], 45.0)

    def test_only_scaled_sources_move(self):
        net = {"nodes": [{"id": "a"}, {"id": "b"}, {"id": "amb", "fixed_c": 0.0}],
               "links": [{"a": "a", "b": "amb", "kind": "conductance", "g_w_k": 1.0},
                         {"a": "b", "b": "amb", "kind": "conductance", "g_w_k": 1.0}],
               "sources": [{"node": "a", "w": 1.0}, {"node": "b", "w": 1.0}]}
        f, r = thermal.power_for(net, "a", 3.0, scale_ids={"a"})
        self.assertAlmostEqual(f, 3.0, places=3)
        self.assertAlmostEqual(r["t_c"]["b"], 1.0, places=9)


class Correlations(unittest.TestCase):
    def test_radiation_coefficient(self):
        """eps sigma (T1^2 + T2^2)(T1 + T2) at 350 K and 300 K, eps 1."""
        h = thermal.h_radiation(76.85, 26.85, 1.0)
        t1, t2 = 350.0, 300.0
        self.assertAlmostEqual(h, 5.670374419e-8 * (t1 ** 2 + t2 ** 2) * (t1 + t2), places=9)

    def test_air_at_300_k(self):
        p = thermal.air(26.85)
        self.assertAlmostEqual(p["k"], 26.3e-3, places=6)
        self.assertAlmostEqual(p["nu"], 15.89e-6, places=9)

    def test_vertical_plate_by_hand(self):
        """Churchill and Chu, laminar: 0.1 m plate at 50 C in 20 C air."""
        h = thermal.h_natural(50.0, 20.0, "vertical", 0.1)
        p = thermal.air(35.0)
        ra = 9.81 * (1 / 308.15) * 30.0 * 0.1 ** 3 / (p["nu"] * p["alpha"])
        nu = 0.68 + 0.670 * ra ** 0.25 / (1 + (0.492 / p["pr"]) ** (9 / 16)) ** (4 / 9)
        self.assertAlmostEqual(h, nu * p["k"] / 0.1, places=9)
        self.assertTrue(4.0 < h < 6.0, h)

    def test_down_facing_is_weaker_than_up_facing(self):
        self.assertLess(thermal.h_natural(50, 20, "down", 0.05), thermal.h_natural(50, 20, "up", 0.05))

    def test_no_temperature_difference_no_convection(self):
        self.assertEqual(thermal.h_natural(20, 20, "vertical", 0.1), 0.0)

    def test_air_gap_with_radiation(self):
        """A 2 mm air gap, 0.01 m2, both faces eps 0.9: k A / d + eps_eff h_r A."""
        g = thermal.link_g({"kind": "gap", "area_m2": 0.01, "thickness_m": 2e-3, "emissivity": [0.9, 0.9]}, 60, 50)
        k = thermal.air(55)["k"]
        eff = 1 / (1 / 0.9 + 1 / 0.9 - 1)
        self.assertAlmostEqual(g, k * 0.01 / 2e-3 + thermal.h_radiation(60, 50, eff) * 0.01, places=9)


class Errors(unittest.TestCase):
    def test_floating_network_is_refused(self):
        with self.assertRaises(ValueError):
            thermal.solve({"nodes": [{"id": "a"}], "links": [], "sources": [{"node": "a", "w": 1}]})

    def test_unknown_node_is_refused(self):
        with self.assertRaises(ValueError):
            thermal.solve({"nodes": [{"id": "a", "fixed_c": 0}], "links": [{"a": "a", "b": "x", "kind": "conductance",
                                                                             "g_w_k": 1}], "sources": []})


if __name__ == "__main__":
    unittest.main()
