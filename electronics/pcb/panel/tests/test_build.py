"""odw pcb panel --build: KiKit in KiCad's Python draws the probe fixture's panel, so that a KiKit or KiCad change
that breaks the build fails here. Skipped when KiCad is not installed; fails when KiKit is missing from KiCad's
Python (env/setup.sh installs it from kikit-requirements.txt).

Run from electronics/pcb/panel: python3 -m unittest discover tests
"""
import os
import re
import subprocess
import sys
import tempfile
import unittest

for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import panel  # noqa: E402

FIXTURE = os.path.join(HERE, "fixtures", "probe", "b-panel.toml")


def _kicad():
    try:
        return panel.kicad_python()
    except FileNotFoundError:
        return None


@unittest.skipUnless(_kicad(), "KiCad 10 is not installed")
class Build(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        r = subprocess.run([_kicad(), "-c", "import kikit"], capture_output=True, text=True)
        if r.returncode:
            raise AssertionError("KiKit is not in KiCad's Python: run env/setup.sh")
        cls.tmp = tempfile.TemporaryDirectory()
        cfg = panel.load(FIXTURE)
        cls.pcb = panel.build(cfg, panel.compute(cfg), cls.tmp.name)
        with open(cls.pcb) as fh:
            cls.text = fh.read()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_the_panel_has_the_planned_size(self):
        """The outline's extent on Edge.Cuts: 54 x 122 mm (the plan's layout)."""
        xs, ys = [], []
        for block in re.finditer(r"\n\t\(gr_\w+(.*?)\n\t\)", self.text, re.S):
            if '(layer "Edge.Cuts")' in block.group(1):
                for m in re.finditer(r"\((?:start|end|mid|xy) ([-\d.]+) ([-\d.]+)\)", block.group(1)):
                    xs.append(float(m.group(1)))
                    ys.append(float(m.group(2)))
        self.assertAlmostEqual(max(xs) - min(xs), 54.0, delta=0.05)
        self.assertAlmostEqual(max(ys) - min(ys), 122.0, delta=0.05)

    def test_the_coupons_and_the_tabs_are_drawn(self):
        self.assertIn('"TDR_SE50-L1"', self.text)
        self.assertIn('"TDR_D100-L1_P"', self.text)
        # the single-ended coupon: its signal and two ground vias at each end; the pair: two signals and two grounds
        self.assertEqual(self.text.count("(via"), 2 * 3 + 2 * 4)

    def test_gerbers_and_drill_files(self):
        g = os.listdir(os.path.join(self.tmp.name, "gerbers"))
        self.assertTrue(any(f.endswith("Edge_Cuts.gm1") for f in g))
        self.assertTrue(any(f.endswith(".drl") for f in g))


if __name__ == "__main__":
    unittest.main()
