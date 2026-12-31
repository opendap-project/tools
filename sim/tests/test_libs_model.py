"""Tests for a [[model]] whose file comes from the libs release a study's component pins (source = "libs").

The fixture is a scratch libs repository with a tag and a scratch component that pins it in component.toml; the
checks are commands, so no ngspice is needed. Run from this folder: python3 -m unittest discover tests
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

# Tests never inherit a hook's GIT_* variables (HL-64): under pre-commit, git exports GIT_DIR, GIT_INDEX_FILE and
# others, and a fixture's git would act on the repository being committed.
for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "__main__.py")
MODEL = b"* generic model\n.subckt GEN a b\nR1 a b 1k\n.ends\n"
TAG = "v9.9.9"


def git(repo, *args):
    subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args],
                   check=True, capture_output=True)


class LibsModel(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.libs = os.path.join(self.tmp, "libs")
        os.makedirs(os.path.join(self.libs, "spice"))
        with open(os.path.join(self.libs, "spice", "gen.lib"), "wb") as f:
            f.write(MODEL)
        git(self.tmp, "init", "-q", self.libs)
        git(self.libs, "add", "spice/gen.lib")
        git(self.libs, "commit", "-q", "-m", "model")
        git(self.libs, "tag", TAG)
        self.board = os.path.join(self.tmp, "board")
        self.study = os.path.join(self.board, "studies", "spice", "gen")
        os.makedirs(self.study)
        git(self.tmp, "init", "-q", self.board)
        with open(os.path.join(self.board, ".gitignore"), "w") as f:
            f.write("studies/**/models/\nstudies/**/results/\n")
        self.pin(f'[consumes]\nlibs = "{TAG}"\n')
        self.env = dict(os.environ, ODAP_LIBS_DIR=self.libs, XDG_CACHE_HOME=os.path.join(self.tmp, "cache"))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def pin(self, text):
        with open(os.path.join(self.board, "component.toml"), "w") as f:
            f.write(text)

    def checks(self, path="spice/gen.lib", sha=None, extra=""):
        sha = sha or hashlib.sha256(MODEL).hexdigest()
        with open(os.path.join(self.study, "checks.toml"), "w") as f:
            f.write('version = 1\n\n[[model]]\nid = "gen"\nsource = "libs"\n'
                    f'path = "{path}"\ndest = "models/gen.lib"\nsha256 = "{sha}"\n{extra}\n'
                    '[[check]]\nid = "uses-gen"\ncommand = ["sh", "-c", "test -f models/gen.lib && echo v = 1"]\n'
                    'measure = "v"\nmax = 2\nsource = "FIXTURE-L1"\nmodels = ["gen"]\n')

    def run_tool(self, *args):
        return subprocess.run([sys.executable, TOOL, *args], cwd=self.board, capture_output=True, text=True,
                              env=self.env)

    def dest(self):
        return os.path.join(self.study, "models", "gen.lib")

    def test_fetch_copies_the_model_from_the_pinned_libs(self):
        self.checks()
        r = self.run_tool("fetch")
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(self.dest(), "rb") as f:
            self.assertEqual(f.read(), MODEL)
        r = self.run_tool("--only", "gen/uses-gen")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_run_fetch_places_it_before_the_checks(self):
        self.checks()
        r = self.run_tool("--fetch", "--only", "gen/uses-gen")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_missing_model_blocks_the_check(self):
        self.checks()
        r = self.run_tool("--only", "gen/uses-gen")
        self.assertEqual(r.returncode, 1)
        self.assertIn("BLOCKED", r.stdout)

    def test_list_and_dry_run_name_the_source_and_tag(self):
        self.checks()
        r = self.run_tool("list", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        doc = json.loads(r.stdout)
        self.assertEqual(doc["models"], [{"study": "gen", "id": "gen", "source": "libs", "tag": TAG,
                                          "path": "spice/gen.lib", "dest": "models/gen.lib"}])
        r = self.run_tool("fetch", "--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"would fetch gen/gen from libs {TAG} spice/gen.lib", r.stderr)
        self.assertFalse(os.path.exists(self.dest()))

    # ---------------------------------------------------------- negative controls

    def test_a_model_the_release_lacks_is_refused(self):
        self.checks(path="spice/absent.lib")
        r = self.run_tool("fetch")
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"spice/absent.lib is not in libs {TAG}", r.stderr)
        self.assertFalse(os.path.exists(self.dest()))

    def test_an_unpinned_libs_is_refused(self):
        self.checks()
        self.pin('[consumes]\ntools = "v0.5.28"\n')
        r = self.run_tool("fetch")
        self.assertEqual(r.returncode, 1)
        self.assertIn("pins no libs release", r.stderr)
        self.assertFalse(os.path.exists(self.dest()))

    def test_a_study_outside_any_component_is_refused(self):
        self.checks()
        os.remove(os.path.join(self.board, "component.toml"))
        r = self.run_tool("fetch")
        self.assertEqual(r.returncode, 1)
        self.assertIn("pins no libs release", r.stderr)

    def test_a_libs_checkout_off_the_tag_is_refused(self):
        self.checks()
        with open(os.path.join(self.libs, "spice", "gen.lib"), "ab") as f:
            f.write(b"* changed after the tag\n")
        git(self.libs, "commit", "-q", "-am", "later")
        r = self.run_tool("fetch")
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"pins {TAG}", r.stderr)
        self.assertFalse(os.path.exists(self.dest()))

    def test_a_release_with_another_model_fails_its_hash(self):
        self.checks(sha="0" * 64)
        r = self.run_tool("fetch")
        self.assertEqual(r.returncode, 1)
        self.assertIn("sha256", r.stderr)
        self.assertFalse(os.path.exists(self.dest()))

    def test_a_path_leaving_the_release_is_invalid(self):
        for bad in ("../board/component.toml", "/etc/hosts", "spice/../../x.lib"):
            self.checks(path=bad)
            r = self.run_tool("list")
            self.assertEqual(r.returncode, 1, bad)
            self.assertIn("path must be inside the libs release", r.stderr)

    def test_a_link_out_of_the_release_is_refused(self):
        outside = os.path.join(self.tmp, "outside.lib")
        with open(outside, "wb") as f:
            f.write(MODEL)
        os.symlink(outside, os.path.join(self.libs, "spice", "link.lib"))
        self.checks(path="spice/link.lib")
        r = self.run_tool("fetch")
        self.assertEqual(r.returncode, 1)
        self.assertIn("resolves outside", r.stderr)

    def test_vendor_keys_on_a_libs_model_are_invalid(self):
        self.checks(extra='mpn = "X1"\n')
        r = self.run_tool("list")
        self.assertEqual(r.returncode, 1)
        self.assertIn("unknown keys", r.stderr)


if __name__ == "__main__":
    unittest.main()
