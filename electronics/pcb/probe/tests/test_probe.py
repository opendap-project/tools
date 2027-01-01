"""odw pcb probe: every net reaches a flying-probe target (a pad of a target footprint, large enough, on a probed
side; on a flex also over a stiffener on the opposite face, under none on its own, and clear of every bend zone
and its margin)."""

import json
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import probe  # noqa: E402

FIX = os.path.join(HERE, "fixtures")
BOARD, CFG = os.path.join(FIX, "flex.kicad_pcb"), os.path.join(FIX, "flex.toml")


def rows(cfg=None):
    c = probe.load_config(CFG)
    c.update(cfg or {})
    return {r["net"]: r for r in probe.check(BOARD, c)}


class Probe(unittest.TestCase):
    def test_a_net_with_a_pad_on_the_stiffener_passes(self):
        r = rows()
        self.assertEqual(r["A"]["state"], "pass")
        self.assertEqual(r["A"]["targets"], ["R1.1"])

    def test_kicad_10_names_a_pad_s_net_without_its_number(self):
        self.assertIn("A", rows())                          # R1.1 is (net "A"), the others (net 1 "A")

    def test_one_good_target_is_enough(self):
        r = rows()
        self.assertEqual(r["B"]["state"], "pass")            # R1.2 on the stiffener; R2.2 in the bend
        self.assertEqual(r["B"]["targets"], ["R1.2"])

    def test_a_pad_in_a_bend_zone_or_its_margin_is_no_target(self):
        r = rows()
        self.assertEqual(r["C"]["state"], "fail")
        self.assertIn("bend", r["C"]["why"])

    def test_a_footprint_that_is_no_target_is_not_probed(self):
        r = rows()
        self.assertEqual(r["D"]["state"], "fail")
        self.assertIn("U1.A1", r["D"]["why"])

    def test_a_pad_under_the_minimum_is_no_target(self):
        r = rows()
        self.assertEqual(r["E"]["state"], "fail")
        self.assertIn("0.20", r["E"]["why"])
        self.assertEqual(rows({"min_target_mm": 0.2, "stiffened": False})["E"]["state"], "pass")

    def test_a_side_not_probed_gives_no_target(self):
        self.assertEqual(rows({"sides": ["F"], "min_target_mm": 0.2, "stiffened": False})["E"]["state"], "fail")

    def test_a_stiffener_on_the_pad_s_own_face_covers_it(self):
        r = rows({"min_target_mm": 0.2})                     # R3 is on the back, over the back's FR-4
        self.assertEqual(r["E"]["state"], "fail")
        self.assertIn("covered", r["E"]["why"])

    def test_off_the_stiffener_fails_only_on_a_flex(self):
        self.assertEqual(rows()["C"]["state"], "fail")
        self.assertEqual(rows({"stiffened": False, "bend_margin_mm": None})["C"]["state"], "pass")

    def test_every_pad_mode_needs_each_end_of_a_net(self):
        r = rows({"every_pad": True})                       # a bare board's opens test probes every land
        self.assertEqual(r["A"]["state"], "pass")
        self.assertEqual(r["B"]["state"], "fail")            # R2.2 sits in the bend's margin
        self.assertIn("R2.2", r["B"]["why"])
        self.assertEqual(r["B"]["targets"], ["R1.2"])

    def test_unnamed_nets_are_left_out(self):
        self.assertNotIn("", rows())

    def test_cli_json_and_exit(self):
        p = subprocess.run([sys.executable, os.path.join(os.path.dirname(HERE), "probe.py"), BOARD, "--config", CFG,
                            "--json"], capture_output=True, text=True)
        self.assertEqual(p.returncode, 1, p.stderr)
        s = json.loads(p.stdout)
        self.assertEqual((s["nets"], s["fail"]), (5, 3))


if __name__ == "__main__":
    unittest.main()
