"""odw dru test BOARD.kicad_pcb runs only the DRC check, with the engine of the tools release the board's component
pins ([consumes] tools, or ODAP_TOOLS_DIR), as odw sch does (HL-139): a product's rule test board is checked by the
drctest.py its pin names, not by whichever tools checkout runs the command.

Run from pcb/dru: python3 -m unittest tests.test_pinned
"""
import os
import shutil
import stat
import subprocess
import tempfile
import unittest

for _k in [k for k in os.environ if k.startswith("GIT_")]:   # tests never inherit a hook's GIT_* (HL-64)
    del os.environ[_k]

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.realpath(os.path.join(HERE, "..", "..", "..", ".."))
ODW_DRU = os.path.join(TOOLS, "electronics", "bin", "odw-dru")
FAKE = """#!/usr/bin/env python3
import os, sys
print("pinned drctest:", *sys.argv[1:], "(from", os.environ.get("ODAP_DRU_ENGINE", "nowhere") + ")")
"""


def run(*args, cwd=None, **env):
    e = {k: v for k, v in os.environ.items() if k not in ("ODAP_TOOLS_DIR", "ODAP_DRU_ENGINE")}
    e.update(env)
    r = subprocess.run([ODW_DRU, *args], capture_output=True, text=True, env=e, cwd=cwd, timeout=120)
    return r.returncode, r.stdout + r.stderr


class PinnedEngine(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.pcb = os.path.join(self.tmp, "board", "rules-test.kicad_pcb")
        os.makedirs(os.path.dirname(self.pcb))

    def fake_tools(self, with_drctest=True):
        root = os.path.join(self.tmp, "tools")
        folder = os.path.join(root, "electronics", "pcb", "dru")
        os.makedirs(folder)
        if with_drctest:
            path = os.path.join(folder, "drctest.py")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(FAKE)
            os.chmod(path, stat.S_IRWXU)
        return root

    def test_another_tools_checkout_runs_its_own_check(self):
        status, out = run("test", self.pcb, ODAP_TOOLS_DIR=self.fake_tools())
        self.assertEqual(status, 0, out)
        self.assertIn(f"pinned drctest: {self.pcb} (from {TOOLS})", out)

    def test_this_checkout_runs_here(self):
        # no .kicad_dru or expected.json beside the board: this checkout's drctest reports it, without KiCad
        status, out = run("test", self.pcb, ODAP_TOOLS_DIR=TOOLS)
        self.assertEqual(status, 1, out)
        self.assertNotIn("pinned drctest", out)
        self.assertIn("missing rules-test.kicad_dru", out)

    def test_a_pinned_checkout_without_the_check_is_refused(self):
        status, out = run("test", self.pcb, ODAP_TOOLS_DIR=self.fake_tools(with_drctest=False))
        self.assertEqual(status, 2, out)
        self.assertIn("has no electronics/pcb/dru/drctest.py", out)
        self.assertIn("error engine.missing", out)

    def test_boards_and_data_are_not_mixed(self):
        status, out = run("test", self.pcb, os.path.join(self.tmp, "testboard.toml"), ODAP_TOOLS_DIR=TOOLS)
        self.assertEqual(status, 2, out)
        self.assertIn("error input.invalid", out)

    def test_testboard_data_stays_with_this_checkout(self):
        # a testboard.toml regenerates boards with this checkout's builder: no hand-over, whatever the pin
        status, out = run("test", os.path.join(self.tmp, "nonexistent", "testboard.toml"),
                          ODAP_TOOLS_DIR=self.fake_tools())
        self.assertEqual(status, 1, out)
        self.assertNotIn("pinned drctest", out)


if __name__ == "__main__":
    unittest.main()
