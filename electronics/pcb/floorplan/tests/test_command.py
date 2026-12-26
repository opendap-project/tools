"""odw pcb floorplan end to end on the test configuration (needs KiCad; skipped without it).

Run from electronics/pcb/floorplan: python3 -m unittest discover tests
"""
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest

for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]

HERE = os.path.dirname(os.path.abspath(__file__))
ELECTRONICS = os.path.normpath(os.path.join(HERE, "..", "..", ".."))
TOOL = os.path.join(ELECTRONICS, "bin", "odw-pcb")
FIX = os.path.join(HERE, "fixtures")
CONFIG = os.path.join(FIX, "study", "floorplan.toml")
APP = os.environ.get("KICAD_APP", "/Applications/KiCad/KiCad.app")
KPY = os.environ.get("KICAD_PYTHON", os.path.join(APP, "Contents/Frameworks/Python.framework/Versions/Current/bin/python3"))
ENV = dict(os.environ, ODAP_KICAD_LIB_DIR=os.path.join(FIX, "kicad"))


def run(*args):
    return subprocess.run([TOOL, "floorplan", *args], capture_output=True, text=True, env=ENV, timeout=300,
                          stdin=subprocess.DEVNULL)


def digest(folder):
    return {f: hashlib.sha256(open(os.path.join(folder, f), "rb").read()).hexdigest() for f in sorted(os.listdir(folder))}


class Usage(unittest.TestCase):
    def test_dry_run_json_names_the_outputs(self):
        r = run("--dry-run", "--json", CONFIG)
        self.assertEqual(r.returncode, 0, r.stderr)
        doc = json.loads(r.stdout)
        self.assertEqual(doc["schema"], "opendap.pcb-floorplan/v1")
        self.assertEqual([os.path.basename(f) for f in doc["outputs"]],
                         ["fp-test.result.json", "fp-test.kicad_pcb", "fp-test.kicad_pro", "fp-test.kicad_dru"])

    def test_a_missing_key_is_a_configuration_error(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        bad = os.path.join(tmp, "bad.toml")
        with open(bad, "w") as f:
            f.write('name = "x"\n')
        r = run("--json", bad)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(json.loads(r.stdout)["code"], "config.invalid")


@unittest.skipUnless(os.access(KPY, os.X_OK), "KiCad's Python not found")
class Build(unittest.TestCase):
    def setUp(self):
        self.out = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.out)

    def test_budget_board_and_reproducibility(self):
        r = run("--json", "--out", self.out, CONFIG)
        self.assertEqual(r.returncode, 0, r.stderr)
        budget = json.loads(r.stdout)["budget"]
        left, right = budget["zones"]["LEFT"], budget["zones"]["RIGHT"]
        # courtyard bounding boxes, the line width included: 4 x 4 and 4 x 6 drawn
        self.assertTrue(16.0 < left["courtyard_mm2"]["B"] < 17.0, left["courtyard_mm2"])
        self.assertTrue(24.0 < right["courtyard_mm2"]["E"] < 25.5, right["courtyard_mm2"])
        self.assertEqual(left["front_area_mm2"], 96.0)            # 100 less the hole's 2 x 2 ring
        self.assertEqual(right["front_area_mm2"], 120.0)       # 100 on every layer + 20 front-only
        self.assertEqual(right["back_area_mm2"], 100.0)
        self.assertEqual(budget["board_both_sides_mm2"], 400.0)
        with open(os.path.join(self.out, "fp-test.kicad_pro")) as f:
            self.assertEqual(json.load(f)["meta"]["filename"], "fp-test.kicad_pro")
        pcb = open(os.path.join(self.out, "fp-test.kicad_pcb")).read()
        for name in ("ZONE_LEFT", "ZONE_RIGHT", "ZONE_CORRIDOR", "KEEP_BACK", '"test"', "MountingHole_2.2mm"):
            self.assertIn(name, pcb)
        first = digest(self.out)
        again = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, again)
        self.assertEqual(run("--out", again, CONFIG).returncode, 0)
        self.assertEqual(digest(again), first)

    def test_edge_part_sits_on_its_edge(self):
        self.assertEqual(run("--out", self.out, CONFIG).returncode, 0)
        code = ("import pcbnew,sys;b=pcbnew.LoadBoard(sys.argv[1]);fp=b.FindFootprintByReference('J1');"
                "print(pcbnew.ToMM(fp.GetCourtyard(pcbnew.B_CrtYd).BBox().GetBottom()))")
        p = subprocess.run([KPY, "-c", code, os.path.join(self.out, "fp-test.kicad_pcb")], capture_output=True, text=True)
        self.assertAlmostEqual(float(p.stdout.strip()), 105.0, places=4)   # origin 100 + half height 5


if __name__ == "__main__":
    unittest.main()
