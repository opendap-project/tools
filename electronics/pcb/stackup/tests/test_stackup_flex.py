"""Tests for odw stackup format v2 (flex, RFC 0023): coverlay, adhesive, shield and stiffener layers, regions,
hatched reference planes, conductor loss and conductor sizing. Fixtures: tests/fixtures/flex-2l.toml and
flex-4l.toml, cross-checked against an independent finite-difference solver (their headers).

Run from the repository root: python3 -m unittest discover tests
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

for _k in [k for k in os.environ if k.startswith("GIT_")]:   # tests never inherit a hook's GIT_* (HL-64)
    del os.environ[_k]

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "..", "..", "bin", "odw-stackup")
F2 = os.path.join(HERE, "fixtures", "flex-2l.toml")
F4 = os.path.join(HERE, "fixtures", "flex-4l.toml")


@unittest.skipIf(shutil.which("uv") is None, "uv not on PATH")
class FlexStackup(unittest.TestCase):
    def run_json(self, *args, rc=0):
        r = subprocess.run([TOOL, *args, "--json"], capture_output=True, text=True)
        self.assertEqual(r.returncode, rc, r.stderr + r.stdout)
        return json.loads(r.stdout)

    def variant(self, path, old, new):
        with open(path) as f:
            text = f.read()
        self.assertIn(old, text)
        fd, out = tempfile.mkstemp(suffix=".toml")
        with os.fdopen(fd, "w") as f:
            f.write(text.replace(old, new, 1))
        self.addCleanup(os.remove, out)
        return out

    def z(self, path, cls, rc=0):
        d = self.run_json("check", path, "--no-corners", "--only", cls, rc=rc)
        return d["classes"][0]

    def test_design_reports_a_target_no_gap_reaches(self):
        wide = self.variant(F4, 'solve = "width"\ngap_um = 100\nwidth_um = 70', 'solve = "gap"\ngap_um = 100\nwidth_um = 120')
        r = subprocess.run([TOOL, "design", wide, "--only", "D90-L2"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("no gap between", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_stripline_matches_the_reference_solver(self):
        self.assertAlmostEqual(self.z(F4, "D90-L2")["z_ohm"], 89.9, delta=1.0)

    def test_pressed_coverlay_microstrip_matches_the_reference_solver(self):
        self.assertAlmostEqual(self.z(F2, "D100-L1")["z_ohm"], 99.9, delta=1.5)

    def test_pressed_coverlay_lowers_z_against_conformal(self):
        conformal = self.variant(F2, 'name = "CL top"\ntype = "coverlay"', 'name = "CL top"\ntype = "mask"')
        self.assertGreater(self.z(conformal, "D100-L1", rc=1)["z_ohm"], self.z(F2, "D100-L1")["z_ohm"] + 1.0)

    def test_shield_as_reference_lowers_z(self):
        film = self.z(F2, "D100-L1-film", rc=1)["z_ohm"]
        self.assertLess(film, 0.85 * self.z(F2, "D100-L1")["z_ohm"])

    def test_film_over_a_pressed_coverlay_matches_the_reference_solver(self):
        """The coverlay between the line and the film is dielectric, not a cut-out (air). Reference: the
        independent finite-difference solver on this cross-section gives 56.0 ohm at a 1.5 um grid and 54.6 ohm
        at 1 um; agreed value 55 ohm, tolerance 1 ohm. Before the fix this read 71.9 ohm, eps_eff 2.0."""
        film = self.z(F2, "D100-L1-film", rc=1)
        self.assertAlmostEqual(film["z_ohm"], 55.0, delta=1.0)
        # Closed between the film and L2, the field sees only Dk 3.3 to 3.5: eps_eff lies in that range.
        self.assertTrue(3.3 <= film["eps_eff"] <= 3.5, film)

    def test_film_below_a_bottom_coverlay_is_dielectric_too(self):
        """A line on L2 between L1 and a film under the bottom coverlay: every band between its references is
        dielectric (Dk 3.3 to 3.5), so eps_eff lies in that range."""
        path = self.variant(F2, '[[class]]',
                            '[[class]]\nname = "D100-L2-film"\ntype = "diff"\ntarget_ohm = 100\ntolerance_pct = 50\n'
                            'layer = "L2"\nreference = ["L1", "Film bottom"]\nsolve = "width"\ngap_um = 150\n'
                            'width_um = 85\n\n[[class]]')
        path = self.variant(path, 'name = "CL bottom"\ntype = "coverlay"\nthickness_um = 27.5\ner = 3.4\n',
                            'name = "CL bottom"\ntype = "coverlay"\nthickness_um = 27.5\ner = 3.4\n\n'
                            '[[layer]]\nname = "Film bottom"\ntype = "shield"\nthickness_um = 18\n')
        c = self.z(path, "D100-L2-film", rc=1)
        self.assertTrue(3.3 <= c["eps_eff"] <= 3.5, c)

    def test_hatch_bounds(self):
        hatched = 'name = "L2"\nhatch_pitch_um = 400\nhatch_line_um = %s\n'
        full = self.variant(F2, 'name = "L2"\n', hatched % 399)
        self.assertAlmostEqual(self.z(full, "D100-L1")["z_ohm"], self.z(F2, "D100-L1")["z_ohm"], delta=0.3)
        sparse = self.z(self.variant(F2, 'name = "L2"\n', hatched % 150), "D100-L1", rc=1)
        lo, hi = sparse["hatch_z_range_ohm"]
        self.assertLess(lo, sparse["z_ohm"])
        self.assertGreater(hi, sparse["z_ohm"])
        self.assertGreater(lo, 100.5)

    def test_loss_matches_the_reference_solver(self):
        d = self.run_json("loss", F4)
        rows = {r["frequency_ghz"]: r for r in d["items"][0]["rows"]}
        self.assertAlmostEqual(rows[2.5]["conductor_db_per_100mm"], 1.34, delta=0.07)
        self.assertLess(rows[1.25]["conductor_db_per_100mm"], rows[2.5]["conductor_db_per_100mm"])
        diel = {x["tan_delta"]: x["db"] for x in rows[2.5]["dielectric_db_per_100mm"]}
        self.assertAlmostEqual(diel[0.02], 4 * diel[0.005], places=2)

    def test_loss_over_a_hatch_is_refused(self):
        path = self.variant(F2, 'name = "L2"\n', 'name = "L2"\nhatch_pitch_um = 400\nhatch_line_um = 150\n')
        r = subprocess.run([TOOL, "loss", path, "--only", "D100-L1"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("hatched", r.stderr)

    def test_conductor_sizing(self):
        d = self.run_json("conductor", F4, rc=1)
        by = {o["name"]: o for o in d["items"]}
        self.assertEqual(by["VBUS"]["where"], "internal")
        self.assertAlmostEqual(by["VBUS"]["required_width_mm"], 18.15, delta=0.02)
        self.assertTrue(by["VBUS"]["ok"])
        self.assertAlmostEqual(by["VBUS"]["resistance_mohm"], 7.77, delta=0.05)
        self.assertEqual(by["GND outer"]["where"], "external")
        self.assertEqual(by["GND outer"]["copper_um"], 18)
        self.assertFalse(by["GND outer"]["ok"])
        self.assertFalse(d["ok"])

    def test_edge_coupling_of_a_microstrip_under_a_pressed_coverlay(self):
        """Same-layer coupling with one reference plane (an outer layer): the cross-section is the class's own,
        coverlay and air included, so each trace reads the single-ended Z of the line and Kb falls with spacing."""
        cases = "".join(
            f'\n[[coupling]]\nname = "{n}"\nlayers = ["L1", "L1"]\nreference = ["L2"]\nwidth_um = 85\n'
            f'offset_um = {o}\n' for n, o in (("near", 385), ("far", 685)))
        path = self.variant(F2, "[[class]]", cases + "\n[[class]]")
        out = {o["name"]: o for o in self.run_json("coupling", path)["items"]}
        self.assertGreater(out["near"]["kb_pct"], out["far"]["kb_pct"])
        self.assertGreater(out["far"]["kb_pct"], 0)
        self.assertAlmostEqual(out["near"]["z_a_ohm"], out["near"]["z_b_ohm"], delta=0.2)
        self.assertTrue(40 < out["far"]["z_a_ohm"] < 80, out["far"])

    def test_regions_and_region_only_layers(self):
        d = self.run_json("stack", F4)
        self.assertNotIn("Stiffener", [r["name"] for r in d["layers"]])
        reg = {r["name"]: r["thickness_mm"] for r in d["regions"]}
        self.assertAlmostEqual(reg["flex"], d["finished_mm"], places=4)
        self.assertAlmostEqual(reg["stiffened tail"] - reg["flex"], 0.25, places=4)
        too_thin = self.variant(F4, "max_mm = 0.6", "max_mm = 0.5")
        self.assertFalse(self.run_json("stack", too_thin, rc=1)["ok"])

    def test_v2_types_and_keys_are_refused_in_v1(self):
        for old, new in (("version = 2", "version = 1"), ('type = "stiffener"', 'type = "steel"'),
                         ('layers = ["CL top", "L1"', 'layers = ["CL top", "L9"')):
            path = self.variant(F4, old, new)
            r = subprocess.run([TOOL, "stack", path], capture_output=True, text=True)
            self.assertEqual(r.returncode, 2, (old, r.stdout))

    def test_bad_hatch(self):
        path = self.variant(F2, 'name = "L2"\n', 'name = "L2"\nhatch_pitch_um = 100\nhatch_line_um = 150\n')
        r = subprocess.run([TOOL, "stack", path], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("hatch", r.stderr)


if __name__ == "__main__":
    unittest.main()
