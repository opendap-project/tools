"""The KiCad side of odw route on a fixture board built in code (needs KiCad 10's Python; skipped without it).

Run from electronics/pcb/route: python3 -m unittest discover tests
"""

# SPDX-FileCopyrightText: 2026 The OpenDAP Project
# SPDX-License-Identifier: GPL-3.0-or-later

import json
import os
import subprocess
import tomllib
import tempfile
import unittest

for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]

HERE = os.path.dirname(os.path.abspath(__file__))
FX = os.path.join(HERE, "fixtures")
KPY = os.environ.get("KICAD_PYTHON") or \
    "/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3"


@unittest.skipUnless(os.path.exists(KPY), "KiCad's Python not found")
class KiCadSide(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(FX, "tiny.toml"), "rb") as fh:
            p = tomllib.load(fh)
        fd, cls.pj = tempfile.mkstemp(suffix=".json")
        with os.fdopen(fd, "w") as fh:
            json.dump(p, fh)
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        r = subprocess.run([KPY, os.path.join(HERE, "kicad_fixture.py"), cls.pj,
                            os.path.join(FX, "tiny-route.json")], capture_output=True, text=True, env=env)
        os.remove(cls.pj)
        if r.returncode:
            raise AssertionError(r.stderr)
        cls.out = json.loads(r.stdout.strip().splitlines()[-1])

    def test_apply_draws_every_segment(self):
        self.assertEqual(self.out["tracks"], 2)

    def test_apply_twice_saves_the_same_file(self):
        self.assertTrue(self.out["byte_identical"])

    def test_a_small_change_gives_a_small_diff(self):
        # the moved segment: its end point and its UUID, removed and added (at most 2 x 3 lines when it moves)
        self.assertLessEqual(self.out["moved_diff_lines"], 6)
        self.assertGreater(self.out["moved_diff_lines"], 0)

    def test_a_stacked_via_becomes_one_microvia_per_level(self):
        self.assertEqual(self.out["vias"], [["F.Cu", "In1.Cu", True, 0.1], ["In1.Cu", "In2.Cu", True, 0.125]])

    def test_digest_ignores_copper(self):
        self.assertEqual(self.out["digest"], self.out["digest_after_apply"])
        self.assertRegex(self.out["digest"], "^[0-9a-f]{64}$")

    def test_areas_forbid_other_zones_minus_the_corridor(self):
        a = self.out["areas"]
        # Inner layers: all of ZONE_B; F.Cu: ZONE_B minus the corridor's part inside it.
        self.assertEqual(a["In1.Cu"], 100.0)
        # F.Cu also loses R2's two pads (0.5 x 0.6 mm grown by 0.05 mm: 0.418 mm² each), cut out of the keep-out.
        self.assertAlmostEqual(a["F.Cu"], 96.0 - 2 * 0.418, delta=0.02)

    def test_a_pour_class_route_becomes_a_filled_zone(self):
        self.assertEqual(sorted(self.out["pour"]),
                         [["POUR_SIG", "SIG", "F.Cu", True], ["ROUTE_RAIL", "SIG", "B.Cu", True]])
        self.assertEqual(self.out["pour_tracks"], 0)

    def test_a_plane_cut_by_another_net_reports_each_island(self):
        # GND on In1.Cu over 0..20 mm, a SIG track across it at x 10: two islands, west and east of the track
        west, east = self.out["islands"]["GND|In1.Cu"]
        self.assertEqual(list(self.out["islands"]), ["GND|In1.Cu"])
        self.assertLess(west, 0.5)
        self.assertGreater(east, 10.1)                  # east of the track and its clearance

    def test_forbidden_areas_carry_their_kind_and_layers(self):
        self.assertEqual(self.out["free"], [["F.Cu", "wire_keepout"]])


if __name__ == "__main__":
    unittest.main()
