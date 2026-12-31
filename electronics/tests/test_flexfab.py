"""Tests for pcb/flexfab.py on the flex craft fixtures (pcb/craft/tests/fixtures/flex-*.kicad_pcb).
Run from electronics/: python3 -m unittest tests.test_flexfab
"""
import json
import os
import subprocess
import sys
import unittest

for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TOOL = os.path.join(ROOT, "pcb", "flexfab.py")
FIX = os.path.join(ROOT, "pcb", "craft", "tests", "fixtures")


def run(*args):
    return subprocess.run([sys.executable, "-P", TOOL, *args], capture_output=True, text=True)


class FlexFab(unittest.TestCase):
    def doc(self, name):
        r = run(os.path.join(FIX, name + ".kicad_pcb"))
        return r.returncode, json.loads(r.stdout)

    def test_good(self):
        code, d = self.doc("flex-good")
        self.assertEqual((code, d["schema"], d["process"], d["errors"]), (0, "opendap.flex-fab/v1", "flex", []))
        self.assertEqual([l["role"] for l in d["layers"]], ["B.Stiffener.FR4", "Bend.Lines"])
        self.assertEqual(d["stiffeners"], [{"layer": "B.Stiffener.FR4", "thickness_mm": ["0.2"]}])
        self.assertEqual(d["bends"], [{"name": "BEND1_R1.7_A180_S", "radius_mm": 1.7, "angle_deg": 180.0, "type": "static"}])
        self.assertIn("F.Shield", d["empty_roles"])

    def test_bad(self):
        code, d = self.doc("flex-bad")
        self.assertEqual(code, 1)
        text = " ".join(d["errors"])
        for item in ("CRAFT-201", "CRAFT-204", "CRAFT-212", "CRAFT-208"):
            self.assertIn(item, text)

    def test_rigid_on_a_role_layer(self):
        code, d = self.doc("flex-rigid")
        self.assertEqual((code, d["process"]), (1, "rigid"))

    def test_rigid_board(self):
        code, d = self.doc("good")
        self.assertEqual((code, d["layers"], d["errors"]), (0, [], []))

    def test_table(self):
        r = run(os.path.join(FIX, "flex-good.kicad_pcb"), "--table")
        self.assertIn("inside radius 1.7 mm, angle 180 deg, static", r.stdout)
        self.assertIn("t = 0.2 mm", r.stdout)

    def test_table_prints_each_thickness_once(self):
        sys.path.insert(0, os.path.dirname(TOOL))
        import flexfab
        doc = {"board": "b.kicad_pcb", "process": "flex", "layers": [], "bends": [],
               "stiffeners": [{"layer": "B.Stiffener.FR4", "thickness_mm": ["0.2", "0.2", "0.3", "0.2"]},
                              {"layer": "F.Stiffener.PI", "thickness_mm": []}]}
        out = flexfab.table(doc)
        self.assertIn("B.Stiffener.FR4    t = 0.2, 0.3 mm\n", out)
        self.assertIn("F.Stiffener.PI     t = ? mm\n", out)

    def test_line_modes(self):
        good = os.path.join(FIX, "flex-good.kicad_pcb")
        self.assertEqual(run(good, "--layers").stdout, "User.14\nUser.17\n")
        self.assertIn("F.Shield\n", run(good, "--empty-roles").stdout)
        self.assertEqual(run(good, "--errors").stdout, "")
        bad = run(os.path.join(FIX, "flex-bad.kicad_pcb"), "--errors")
        self.assertEqual(bad.returncode, 1)
        self.assertEqual(len(bad.stdout.splitlines()), 4)

    def test_config_path_is_not_the_board(self):
        good = os.path.join(FIX, "flex-good.kicad_pcb")
        r = run("--config", os.path.join(FIX, "flex-good.craft.toml"), good, "--layers")
        self.assertEqual(r.stdout, "User.14\nUser.17\n")

    def test_process(self):
        self.assertEqual(run(os.path.join(FIX, "flex-good.kicad_pcb"), "--process").stdout, "flex\n")
        self.assertEqual(run(os.path.join(FIX, "good.kicad_pcb"), "--process").stdout, "rigid\n")

    def test_empty_roles_are_the_fixed_names(self):
        out = run(os.path.join(FIX, "flex-bad.kicad_pcb"), "--empty-roles").stdout.split()
        self.assertTrue(set(out) <= {"F.Stiffener.PI", "B.Stiffener.PI", "F.Stiffener.FR4", "B.Stiffener.FR4",
                                     "F.Stiffener.Steel", "B.Stiffener.Steel", "Bend.Lines", "F.Shield", "B.Shield"})

    def test_usage(self):
        self.assertEqual(run().returncode, 2)


if __name__ == "__main__":
    unittest.main()
