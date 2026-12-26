"""Tests for odw sim batch (sim/ngspice.py) and for study discovery under studies/<domain>/<study>/.

The rendering and discovery tests need nothing; the batch runs need ngspice on PATH.
Run from this folder: python3 -m unittest discover tests
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

# Tests never inherit a hook's GIT_* variables (HL-64).
for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import ngspice  # noqa: E402
import simchecks  # noqa: E402

TOOL = os.path.join(HERE, "..", "__main__.py")
NETLIST = """* RC step written to a data file
.param R=1k C=1u
.include parts/rc.inc
V1 in 0 PWL(0 0 1n 1)
X1 in out RC R={R} C={C}
.tran 10u 5m uic
.control
run
wrdata rc.dat v(out)
.endc
.end
"""
SUBCKT = ".subckt RC a b R=1k C=1u\nR1 a b {R}\nC1 b 0 {C} IC=0\n.ends\n"
HAS_NGSPICE = shutil.which(os.environ.get("NGSPICE", "ngspice")) is not None


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


class Render(unittest.TestCase):
    def test_params_include_and_data_file(self):
        out = ngspice.render(NETLIST, {"R": "2k"}, study="/s", results="/s/results", name="r2k")
        self.assertIn(".param R=2k C=1u", out)
        self.assertIn(".include /s/parts/rc.inc", out)
        self.assertIn("wrdata /s/results/r2k.dat v(out)", out)

    def test_an_absolute_include_is_kept(self):
        out = ngspice.render(NETLIST.replace("parts/rc.inc", "/lib/rc.inc"), {}, "/s", "/s/results", "a")
        self.assertIn(".include /lib/rc.inc", out)

    def test_an_unknown_param_is_an_error(self):
        with self.assertRaises(ngspice.RenderError):
            ngspice.render(NETLIST, {"L": "1u"}, "/s", "/s/results", "a")

    def test_two_data_files_are_an_error(self):
        with self.assertRaises(ngspice.RenderError):
            ngspice.render(NETLIST.replace("wrdata rc.dat v(out)", "wrdata a.dat v(out)\nwrdata b.dat v(in)"),
                           {}, "/s", "/s/results", "a")


class Discovery(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def test_studies_by_domain(self):
        write(os.path.join(self.tmp, "studies", "spice", "rc", "checks.toml"), "version = 1\n")
        write(os.path.join(self.tmp, "studies", "power", "buck", "checks.toml"), "version = 1\n")
        base, found = simchecks.discover(self.tmp)
        self.assertEqual(base, os.path.join(self.tmp, "studies"))
        self.assertEqual([os.path.relpath(f, self.tmp) for f in found],
                         ["studies/power/buck/checks.toml", "studies/spice/rc/checks.toml"])

    def test_old_sim_folder_still_found_alongside(self):
        write(os.path.join(self.tmp, "sim", "old", "checks.toml"), "version = 1\n")
        write(os.path.join(self.tmp, "studies", "spice", "rc", "checks.toml"), "version = 1\n")
        _, found = simchecks.discover(self.tmp)
        self.assertEqual([os.path.relpath(f, self.tmp) for f in found],
                         ["sim/old/checks.toml", "studies/spice/rc/checks.toml"])

    def test_a_sim_folder_without_checks_does_not_take_the_report(self):
        # leftovers of the old layout (ignored results/, models/) must not pull the report out of studies/
        os.makedirs(os.path.join(self.tmp, "sim", "results"))
        write(os.path.join(self.tmp, "studies", "spice", "rc", "checks.toml"), "version = 1\n")
        base, found = simchecks.discover(self.tmp)
        self.assertEqual(base, os.path.join(self.tmp, "studies"))
        self.assertEqual([os.path.relpath(f, self.tmp) for f in found], ["studies/spice/rc/checks.toml"])

    def test_a_domain_folder(self):
        write(os.path.join(self.tmp, "studies", "spice", "rc", "checks.toml"), "version = 1\n")
        _, found = simchecks.discover(os.path.join(self.tmp, "studies", "spice"))
        self.assertEqual([os.path.basename(os.path.dirname(f)) for f in found], ["rc"])


class BatchUsage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        write(os.path.join(self.tmp, "rc.cir"), NETLIST)
        write(os.path.join(self.tmp, "parts", "rc.inc"), SUBCKT)

    def run_tool(self, *args, stdin=None):
        return subprocess.run([sys.executable, TOOL, "batch", self.tmp, *args], capture_output=True, text=True,
                              input=stdin, cwd=self.tmp)

    def test_a_bad_cases_file_is_a_usage_error(self):
        r = self.run_tool("--cases", "-", stdin="{not json")
        self.assertEqual(r.returncode, 2, r.stderr)

    def test_dry_run_writes_nothing(self):
        cases = json.dumps({"version": 1, "case": [{"name": "a", "netlist": "rc.cir"}]})
        r = self.run_tool("--cases", "-", "--dry-run", stdin=cases)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("would run a", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "results")))


@unittest.skipUnless(HAS_NGSPICE, "ngspice not on PATH")
class Batch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        write(os.path.join(self.tmp, "rc.cir"), NETLIST)
        write(os.path.join(self.tmp, "parts", "rc.inc"), SUBCKT)
        self.cases = os.path.join(self.tmp, "cases.toml")
        write(self.cases, 'version = 1\n[[case]]\nname = "r1k"\nnetlist = "rc.cir"\n'
                          '[[case]]\nname = "r2k"\nnetlist = "rc.cir"\nparams = { R = "2k" }\n')

    def batch(self, *args):
        r = subprocess.run([sys.executable, TOOL, "batch", self.tmp, "--cases", self.cases, "--json", *args],
                           capture_output=True, text=True, cwd=self.tmp)
        return r.returncode, json.loads(r.stdout) if r.stdout.strip() else None, r.stderr

    def test_runs_then_caches_then_reruns_a_changed_case(self):
        rc, doc, err = self.batch()
        self.assertEqual(rc, 0, err)
        self.assertEqual(doc["schema"], "opendap.sim-batch/v1")
        self.assertEqual([(c["name"], c["status"]) for c in doc["cases"]], [("r1k", "ran"), ("r2k", "ran")])
        for c in doc["cases"]:
            self.assertTrue(os.path.getsize(os.path.join(self.tmp, c["dat"])) > 0)
        rc, doc, _ = self.batch()
        self.assertEqual([c["status"] for c in doc["cases"]], ["cached", "cached"])
        with open(self.cases) as f:
            text = f.read()
        write(self.cases, text.replace('"2k"', '"3k"'))
        rc, doc, _ = self.batch()
        self.assertEqual([c["status"] for c in doc["cases"]], ["cached", "ran"])
        rc, doc, _ = self.batch("--force")
        self.assertEqual([c["status"] for c in doc["cases"]], ["ran", "ran"])

    def test_a_changed_include_reruns(self):
        self.batch()
        write(os.path.join(self.tmp, "parts", "rc.inc"), SUBCKT.replace("R1 a b {R}", "R1 a b {R*1.5}"))
        _, doc, _ = self.batch()
        self.assertEqual([c["status"] for c in doc["cases"]], ["ran", "ran"])

    def test_a_failed_run_is_never_cached(self):
        self.batch()
        dat = os.path.join(self.tmp, "results", "r1k.dat")
        os.remove(os.path.join(self.tmp, "results", "r1k.ok"))      # as after a run that did not finish
        _, doc, _ = self.batch()
        self.assertEqual(doc["cases"][0]["status"], "ran")
        self.assertTrue(os.path.getsize(dat) > 0)

    def test_results_outside_the_study_are_refused(self):
        outside = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, outside)
        os.symlink(outside, os.path.join(self.tmp, "results"))
        rc, _, err = self.batch()
        self.assertEqual(rc, 2, err)
        self.assertEqual(os.listdir(outside), [])

    def test_a_link_in_results_is_not_followed(self):
        os.makedirs(os.path.join(self.tmp, "results"))
        target = os.path.join(self.tmp, "victim.txt")
        write(target, "keep\n")
        os.symlink(target, os.path.join(self.tmp, "results", "r1k.cir"))
        self.batch()
        with open(target) as f:
            self.assertEqual(f.read(), "keep\n")

    def test_a_failing_case_is_an_error(self):
        write(self.cases, 'version = 1\n[[case]]\nname = "bad"\nnetlist = "missing.cir"\n')
        rc, doc, _ = self.batch()
        self.assertEqual(rc, 1)
        self.assertEqual(doc["cases"][0]["status"], "error")


if __name__ == "__main__":
    unittest.main()
