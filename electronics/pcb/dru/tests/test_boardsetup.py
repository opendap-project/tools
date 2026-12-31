"""Tests for pcb/dru/boardsetup.py (the Board Setup minimums at the fab floor) and for compose.py's board_setup
manifest key, on the fixture in tests/fixtures/dru.

Run from the engine's folder: python3 -m unittest discover tests
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import boardsetup  # noqa: E402

TOOL = os.path.join(HERE, "..", "compose.py")
FIXTURE = os.path.join(HERE, "fixtures", "dru")
MANIFEST = "hardware/demo.dru.toml"
PROJECT = "hardware/demo.kicad_pro"
for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]

DRU = """(version 1)
# Source: fab.kicad_dru
(rule "fab clearance"
\t(layer outer)
\t(constraint clearance (min 3mil))
)
(rule "laser drill"
\t(condition "A.Type == 'Via' && A.Via_Type == 'Micro'")
\t(constraint hole_size (min 0.1mm) (max 8mil))
)
(rule "mechanical drill"
\t(condition "A.Type == 'Pad' || (A.Type == 'Via' && A.Via_Type != 'Micro')")
\t(constraint hole_size (min 0.2mm) (max 6.5mm))
)
# Source: product.kicad_dru
(rule "product clearance"
\t(constraint clearance (min 0.05mm))
)
(rule "product silk"
\t(constraint silk_clearance (min 0.15mm))
)
"""


class Floors(unittest.TestCase):
    def test_the_lowest_value_of_any_fab_rule(self):
        self.assertEqual(boardsetup.minimums(DRU)["min_clearance"], 0.0762)

    def test_later_sources_set_no_floor(self):
        m = boardsetup.minimums(DRU)
        self.assertEqual(m["min_silk_clearance"], 0.0)     # only a product rule sets it
        self.assertEqual(m["min_clearance"], 0.0762)        # the product's lower value is not the floor

    def test_drills_split_by_via_type(self):
        m = boardsetup.minimums(DRU)
        self.assertEqual((m["min_microvia_drill"], m["min_through_hole_diameter"]), (0.1, 0.2))

    def test_a_constraint_no_rule_sets_stays_zero(self):
        self.assertEqual(boardsetup.minimums(DRU)["min_hole_to_hole"], 0.0)

    def test_applied_writes_only_when_stale(self):
        pro = {"board": {"design_settings": {"rules": dict(boardsetup.minimums(DRU))}}}
        text = json.dumps(pro, indent=2) + "\n"
        self.assertEqual(boardsetup.applied(text, DRU), text)
        pro["board"]["design_settings"]["rules"]["min_clearance"] = 0.2
        out = json.loads(boardsetup.applied(json.dumps(pro), DRU))
        self.assertEqual(out["board"]["design_settings"]["rules"]["min_clearance"], 0.0762)
        with self.assertRaises(ValueError):
            boardsetup.applied(json.dumps({"board": {"rules": {}}}), DRU)          # no design_settings


class Manifest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.repo = os.path.join(self.tmp, "repo")
        shutil.copytree(FIXTURE, self.repo, ignore=shutil.ignore_patterns("expected.kicad_dru"))
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        with open(self.path(MANIFEST), "a") as fh:
            fh.write("board_setup = true\n")
        self.write_pro({"min_clearance": 0.5, "min_track_width": 0.3})

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def path(self, rel):
        return os.path.join(self.repo, rel)

    def write_pro(self, rules):
        with open(self.path(PROJECT), "w") as fh:
            json.dump({"board": {"design_settings": {"rules": rules}}, "meta": {"version": 3}}, fh, indent=2)
            fh.write("\n")

    def rules(self):
        with open(self.path(PROJECT)) as fh:
            return json.load(fh)["board"]["design_settings"]["rules"]

    def run_tool(self, *args):
        return subprocess.run([sys.executable, TOOL, *args], cwd=self.repo, capture_output=True, text=True)

    def test_compose_sets_the_floor_and_check_passes(self):
        r = self.run_tool("compose", MANIFEST)
        self.assertEqual(r.returncode, 0, r.stderr)
        rules = self.rules()
        self.assertEqual(rules["min_track_width"], 0.1)              # fab-demo: track width 0.1 mm
        self.assertEqual(rules["min_through_hole_diameter"], 0.2)    # fab-demo: via hole 0.2 mm (not micro)
        self.assertEqual(rules["min_clearance"], 0.0)                # the fab rules set none
        r = self.run_tool("check", MANIFEST)
        self.assertEqual(r.returncode, 0, r.stderr)
        before = open(self.path(PROJECT)).read()
        self.assertEqual(self.run_tool("compose", MANIFEST).returncode, 0)
        self.assertEqual(open(self.path(PROJECT)).read(), before)    # nothing to change, nothing written

    def test_check_names_a_minimum_off_the_floor(self):
        self.assertEqual(self.run_tool("compose", MANIFEST).returncode, 0)
        rules = self.rules()
        rules["min_track_width"] = 0.2
        self.write_pro(rules)
        r = self.run_tool("check", "--json", MANIFEST)
        self.assertEqual(r.returncode, 1)
        item = json.loads(r.stdout)["items"][0]
        self.assertEqual(item["status"], "stale")
        self.assertEqual(item["board_setup"]["stale"], {"min_track_width": {"have": 0.2, "floor": 0.1}})
        r = self.run_tool("check", MANIFEST)
        self.assertIn("min_track_width is 0.2, the fab rules' floor is 0.1", r.stderr)

    def test_board_setup_needs_the_project_file(self):
        os.remove(self.path(PROJECT))
        r = self.run_tool("compose", MANIFEST)
        self.assertEqual(r.returncode, 1)
        self.assertIn("needs the project file", r.stderr)

    def test_board_setup_is_a_bool(self):
        text = open(self.path(MANIFEST)).read().replace("board_setup = true", 'board_setup = "yes"')
        with open(self.path(MANIFEST), "w") as fh:
            fh.write(text)
        r = self.run_tool("check", MANIFEST)
        self.assertEqual(r.returncode, 1)
        self.assertIn("'board_setup' is true or false", r.stderr)

    def test_without_the_key_the_project_is_left_alone(self):
        text = open(self.path(MANIFEST)).read().replace("board_setup = true\n", "")
        with open(self.path(MANIFEST), "w") as fh:
            fh.write(text)
        self.assertEqual(self.run_tool("compose", MANIFEST).returncode, 0)
        self.assertEqual(self.rules(), {"min_clearance": 0.5, "min_track_width": 0.3})


if __name__ == "__main__":
    unittest.main()
