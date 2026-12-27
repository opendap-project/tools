"""Tests for pcb/dru/boards.py, a rule set's test boards as data (testboard.toml, HL-20), reached as
`odw dru board` and `odw dru test`.

Without KiCad: the schema and its refusals, the rule names against the rules file, the expected.json the rows imply
and `odw dru board --check`. With KiCad's Python and kicad-cli (ODAP_KICAD_TESTS=1, run under the load rules): the
demo board regenerates byte for byte and passes its DRC check (`odw dru test`).

Run from pcb/dru: python3 -m unittest discover tests
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import boards  # noqa: E402

ENGINE = os.path.join(HERE, "..", "boards.py")
WRAPPER = os.path.join(HERE, "..", "..", "..", "bin", "odw-dru")
DEMO = os.path.join(HERE, "fixtures", "testboards", "demo")
DATA = os.path.join(DEMO, "test", "testboard.toml")
for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]


def run(*args, tool=ENGINE):
    cmd = [tool, *args] if tool == WRAPPER else [sys.executable, tool, *args]
    return subprocess.run(cmd, capture_output=True, text=True)


class Copy:
    """A copy of the demo rule set in a temporary folder, its testboard.toml edited."""

    def __init__(self, edit=None):
        self.tmp = tempfile.mkdtemp()
        self.root = os.path.join(self.tmp, "demo")
        shutil.copytree(DEMO, self.root, symlinks=True)
        self.data = os.path.join(self.root, "test", "testboard.toml")
        if edit:
            with open(self.data, encoding="utf-8") as fh:
                text = fh.read()
            with open(self.data, "w", encoding="utf-8") as fh:
                fh.write(edit(text))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        shutil.rmtree(self.tmp)


class Data(unittest.TestCase):
    def test_expected_from_the_rows(self):
        (board,) = boards.load(DATA)
        self.assertEqual(boards.expected(board), {
            "board_setup_checks": {"solder_mask_bridge": 1}, "pass_column_starts_at_mm": 50.0,
            "rules": {"Demo: Copper clearance": 1, "Demo: Track width": 1}})

    def test_prefix_and_values(self):
        def edit(t):
            return (t.replace('name = "demo-test"', 'name = "demo-test"\nprefix = "Demo: "')
                    .replace('"Demo: Track width"', '"{prefix}Track width"'))
        with Copy(edit) as c:
            (board,) = boards.load(c.data)
            self.assertEqual(board["rows"][0]["name"], "Demo: Track width")
            self.assertEqual(board["values"]["w"]["rule"], "Demo: Track width")
            self.assertEqual(board["mask_min_web"], 4 * 0.0254)

    def test_pass_column_is_testboards(self):
        with open(os.path.join(HERE, "..", "testboard.py"), encoding="utf-8") as fh:
            self.assertIn("PASS_EDGE = %r" % boards.PASS_EDGE, fh.read())

    def test_check_passes(self):
        r = run("board", "--check", DATA)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_check_through_odw_dru(self):
        r = run("board", "--check", DATA, tool=WRAPPER)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_refusals(self):
        cases = {
            "stale expected": (lambda t: t.replace('pad = 0.3', 'pad = 0.3\n\n[[row]]\nkind = "track_width"\n'
                                                   'name = "Demo: Track width"\nlayer = "In1.Cu"'),
                               "demo-test.expected.json: not what the rows give"),
            "unknown rule": (lambda t: t.replace('name = "Demo: Track width"\nlayer', 'name = "Demo: Width"\nlayer'),
                             "rule 'Demo: Width' is not in demo-test.kicad_dru"),
            "rule without row": (lambda t: t.replace('rule = "Demo: Copper clearance"\n', ''),
                                 "rule 'Demo: Copper clearance' has no row"),
            "unknown kind": (lambda t: t.replace('kind = "mask_web"', 'kind = "mask"'), "row 3: unknown kind 'mask'"),
            "unknown shape": (lambda t: t.replace('shape = "track"', 'shape = "arc"', 1), "unknown shape 'arc'"),
            "unknown value": (lambda t: t + '\n[[row]]\nkind = "edge_clearance"\nname = "Demo: Track width"\nwidth = "x"\n',
                              "unknown value 'x'"),
            "unknown layer": (lambda t: t.replace('layer = "F.Cu"', 'layer = "F.Copper"', 1), "unknown layer 'F.Copper'"),
            "schema": (lambda t: t.replace("opendap.dru-testboard/v1", "opendap.other/v1"), "opendap.dru-testboard/v1"),
            "no board": (lambda t: t.replace("[[board]]", "[[boards]]"), "no [[board]]"),
            "name not a file stem": (lambda t: t.replace('name = "demo-test"', 'name = "../demo-test"'),
                                     "a board's name is a file stem"),
        }
        for name, (edit, message) in cases.items():
            with self.subTest(case=name), Copy(edit) as c:
                r = run("board", "--check", c.data)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn(message, r.stdout + r.stderr)

    def test_check_walks_the_repository(self):
        """With no file, every tracked */test/testboard.toml; none found is a failure, so a moved or renamed test/
        folder cannot pass silently."""
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            r = subprocess.run([sys.executable, ENGINE, "board", "--check"], cwd=tmp, capture_output=True, text=True)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("no testboard.toml found", r.stderr)
            shutil.copytree(DEMO, os.path.join(tmp, "kicad", "design-rules", "demo"), symlinks=True)
            subprocess.run(["git", "-C", tmp, "add", "."], check=True)
            r = subprocess.run([sys.executable, ENGINE, "board", "--check"], cwd=tmp, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_usage(self):
        self.assertEqual(run("board").returncode, 2)
        self.assertEqual(run("frobnicate").returncode, 2)
        r = run("board", "--check", "/nonexistent/testboard.toml")
        self.assertEqual(r.returncode, 1)
        self.assertIn("cannot read", r.stdout + r.stderr)


@unittest.skipUnless(os.environ.get("ODAP_KICAD_TESTS") == "1", "KiCad tests: ODAP_KICAD_TESTS=1 (load rules)")
class WithKicad(unittest.TestCase):
    def test_demo_regenerates_and_passes(self):
        r = run("test", DATA)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("demo-test.kicad_pcb: current", r.stdout)
        self.assertIn("PASS", r.stdout)

    def test_a_stale_board_fails(self):
        with Copy() as c:
            pcb = os.path.join(c.root, "test", "demo-test.kicad_pcb")
            with open(pcb, "a", encoding="utf-8") as fh:
                fh.write("\n")
            r = run("test", c.data)
            self.assertEqual(r.returncode, 1)
            self.assertIn("demo-test.kicad_pcb: out of date", r.stdout)

    def test_write(self):
        with Copy() as c:
            for f in ("demo-test.kicad_pcb", "demo-test.kicad_pro", "demo-test.expected.json"):
                os.remove(os.path.join(c.root, "test", f))
            r = run("board", c.data)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            for f in ("demo-test.kicad_pcb", "demo-test.kicad_pro", "demo-test.expected.json"):
                with open(os.path.join(c.root, "test", f), "rb") as a, open(os.path.join(DEMO, "test", f), "rb") as b:
                    self.assertEqual(a.read(), b.read(), f)


if __name__ == "__main__":
    unittest.main()
