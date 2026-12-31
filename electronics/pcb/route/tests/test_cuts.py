"""Fixture tests of the cut budgets ([[cut]]): crossings per layer against the capacity, and the nets a layer
allows across a cut.

Run from electronics/pcb/route: python3 -m unittest discover tests
"""

# SPDX-FileCopyrightText: 2026 The OpenDAP Project
# SPDX-License-Identifier: GPL-3.0-or-later

import copy
import os
import sys
import tomllib
import unittest

for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import cuts  # noqa: E402
import routeprofile as prof  # noqa: E402

FX = os.path.join(HERE, "fixtures")


def profile():
    with open(os.path.join(FX, "tiny.toml"), "rb") as fh:
        p = tomllib.load(fh)
    p["cut"] = [{"name": "frame", "from": [0, 5], "to": [10, 5], "capacity": {"In2.Cu": 2, "B.Cu": 0},
                 "nets": {"In2.Cu": ["/DDR*"]}, "reason": "a frame land on B.Cu"}]
    return p


def track(net, layer, x, y0=4, y1=6):
    return {"net": net, "layer": layer, "width_mm": 0.1, "points": [[x, y0], [x, y1]]}


class Cuts(unittest.TestCase):
    def test_within_budget_passes(self):
        r = cuts.check({"tracks": [track("/DDR DQ0", "In2.Cu", 2), track("/DDR DQ1", "In2.Cu", 3),
                                   track("SIG", "F.Cu", 4)]}, profile())
        self.assertEqual([(c["cut"], c["layer"], c["crossings"], c["capacity"], c["verdict"]) for c in r],
                         [("frame", "B.Cu", 0, 0, "PASS"), ("frame", "In2.Cu", 2, 2, "PASS")])

    def test_over_capacity_fails(self):
        data = {"tracks": [track("/DDR DQ%d" % i, "In2.Cu", 1 + i) for i in range(3)]}
        r = {c["layer"]: c for c in cuts.check(data, profile())}
        self.assertEqual(r["In2.Cu"]["verdict"], "FAIL")
        self.assertIn("3 crossings over a capacity of 2", r["In2.Cu"]["why"][0])

    def test_a_net_the_layer_does_not_allow_fails(self):
        r = {c["layer"]: c for c in cuts.check({"tracks": [track("SIG", "In2.Cu", 2)]}, profile())}
        self.assertEqual(r["In2.Cu"]["verdict"], "FAIL")
        self.assertIn("SIG", r["In2.Cu"]["why"][0])

    def test_each_crossing_counts(self):
        # a net that goes over the cut and back takes two places in it
        t = {"net": "/DDR DQ0", "layer": "In2.Cu", "width_mm": 0.1, "points": [[1, 4], [1, 6], [2, 6], [2, 4]]}
        r = {c["layer"]: c for c in cuts.check({"tracks": [t]}, profile())}
        self.assertEqual(r["In2.Cu"]["crossings"], 2)

    def test_a_track_that_stops_short_does_not_cross(self):
        r = {c["layer"]: c for c in cuts.check({"tracks": [track("/DDR DQ0", "In2.Cu", 2, 4, 4.9),
                                                           track("/DDR DQ1", "In2.Cu", 12)]}, profile())}
        self.assertEqual(r["In2.Cu"]["crossings"], 0)

    def test_profile_validates_cuts(self):
        p = profile()
        prof.check(p)
        bad = copy.deepcopy(p)
        bad["cut"][0]["capacity"] = {"In9.Cu": 1}
        with self.assertRaisesRegex(prof.ProfileError, "In9.Cu"):
            prof.check(bad)
        bad = copy.deepcopy(p)
        del bad["cut"][0]["reason"]
        with self.assertRaisesRegex(prof.ProfileError, "reason"):
            prof.check(bad)
        bad = copy.deepcopy(p)
        bad["cut"][0]["to"] = [10]
        with self.assertRaisesRegex(prof.ProfileError, "from.*to"):
            prof.check(bad)


if __name__ == "__main__":
    unittest.main()
