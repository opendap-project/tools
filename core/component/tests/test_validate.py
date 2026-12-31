"""Tests for odw component (core/bin/odw-component, engine core/component/validate.py) on the board example in tests/fixtures/board (needs uv).

Run from the repository root: python3 -m unittest discover tests
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

# Tests never inherit a hook's GIT_* variables (HL-64): under pre-commit, git exports GIT_DIR, GIT_INDEX_FILE and
# others, and a fixture's git would act on the repository being committed.
for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "..", "bin", "odw-component")
FIXTURE = os.path.join(HERE, "fixtures", "board")


@unittest.skipIf(shutil.which("uv") is None, "uv not on PATH")
class Component(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.repo = os.path.join(self.tmp, "board")
        shutil.copytree(FIXTURE, self.repo)
        self.export = os.path.join(self.repo, "export")
        self.yaml = os.path.join(self.export, "component.yaml")
        with open(self.yaml) as f:
            self.base = f.read()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def validate(self, text=None):
        if text is not None:
            with open(self.yaml, "w") as f:
                f.write(text)
        r = subprocess.run([TOOL, "validate", "--json", self.repo], capture_output=True, text=True)
        self.assertIn(r.returncode, (0, 1), r.stderr)
        return r.returncode, json.loads(r.stdout)["items"][0]

    def test_example_is_valid(self):
        rc, item = self.validate()
        self.assertEqual(rc, 0, item)
        self.assertEqual(item["warnings"], [])

    def test_missing_file(self):
        os.remove(os.path.join(self.export, "board.glb"))
        rc, item = self.validate()
        self.assertEqual(rc, 1)
        self.assertIn("files: board.glb does not exist in export/", item["errors"])

    def test_unlisted_file_warns(self):
        open(os.path.join(self.export, "extra.step"), "w").close()
        rc, item = self.validate()
        self.assertEqual(rc, 0)
        self.assertIn("extra.step is in export/ but not listed in files", item["warnings"])

    def test_mechanics_file_needs_mass_properties(self):
        open(os.path.join(self.export, "body.step"), "w").close()
        text = self.base + "  - path: body.step\n    domain: mechanics\n"
        rc, item = self.validate(text)
        self.assertEqual(rc, 1)
        self.assertTrue(any("mechanics" in e for e in item["errors"]), item)
        rc, item = self.validate(text + "mechanics:\n  mass_g: 12.5\n  center_of_gravity_mm: [1.0, 2.0, 0.5]\n")
        self.assertEqual(rc, 0, item)

    def test_path_outside_export(self):
        rc, item = self.validate(self.base + "  - path: ../hardware/board.kicad_pcb\n    domain: electronics\n")
        self.assertEqual(rc, 1)

    def test_unknown_field_and_domain(self):
        rc, _ = self.validate(self.base + "license: MIT\n")
        self.assertEqual(rc, 1)
        rc, _ = self.validate(self.base.replace("domain: renders", "domain: marketing"))
        self.assertEqual(rc, 1)

    def test_records_domain(self):
        open(os.path.join(self.export, "facts.toml"), "w").close()
        rc, item = self.validate(self.base + "  - path: facts.toml\n    domain: records\n")
        self.assertEqual(rc, 0, item)

    def test_duplicates(self):
        rc, item = self.validate(self.base.replace(
            "interfaces:\n", "interfaces:\n  - name: hat-interface\n    version: \"2\"\n"))
        self.assertEqual(rc, 1)
        self.assertIn("interfaces: hat-interface is listed more than once", item["errors"])

    def test_missing_required(self):
        rc, item = self.validate(self.base.replace("version: v0.1.0\n", ""))
        self.assertEqual(rc, 1)
        self.assertTrue(any("'version' is a required property" in e for e in item["errors"]))

    def test_bad_yaml(self):
        rc, item = self.validate("name: [unclosed\n")
        self.assertEqual(rc, 1)


def git(repo, *args):
    subprocess.run(["git", "-C", repo, "-c", "core.fsmonitor=false", "-c", "tag.gpgSign=false", "-c", "core.editor=false", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                   check=True, capture_output=True)


@unittest.skipIf(shutil.which("uv") is None, "uv not on PATH")
class Export(unittest.TestCase):
    """odw component export: a consumed component's export/ at the tag the consumer pins."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.producer = os.path.join(self.tmp, "maker")
        shutil.copytree(FIXTURE, os.path.join(self.producer, "board"))
        git(self.producer, "init", "-q")
        git(self.producer, "add", ".")
        git(self.producer, "commit", "-q", "-m", "board")
        git(self.producer, "tag", "-a", "-m", "v0.1.0", "v0.1.0")
        self.consumer = os.path.join(self.tmp, "user")
        os.makedirs(self.consumer)
        self.pin("v0.1.0")
        self.env = {**os.environ, "ODAP_MAKER_DIR": self.producer}

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def pin(self, tag):
        with open(os.path.join(self.consumer, "component.toml"), "w") as f:
            f.write(f'[consumes]\nmaker = "{tag}"\n')

    def export(self, *args):
        r = subprocess.run([TOOL, "export", "--json", "maker", "board", "--consumer", self.consumer, *args],
                           capture_output=True, text=True, env=self.env)
        self.assertIn(r.returncode, (0, 1, 2), r.stderr)
        doc = json.loads(r.stdout)
        return r.returncode, doc

    def test_the_pinned_export(self):
        rc, doc = self.export()
        self.assertEqual(rc, 0, doc)
        self.assertEqual(doc["path"], os.path.join(os.path.realpath(self.producer), "board", "export"))
        self.assertEqual(doc["version"], "v0.1.0")
        r = subprocess.run([TOOL, "export", "maker", "board", "--consumer", self.consumer],
                           capture_output=True, text=True, env=self.env)
        self.assertEqual(r.stdout.strip(), doc["path"])

    def test_no_pin(self):
        with open(os.path.join(self.consumer, "component.toml"), "w") as f:
            f.write('[consumes]\nlibs = "v0.3.0"\n')
        rc, doc = self.export()
        self.assertEqual((rc, doc["error"]["code"]), (2, "component.not_pinned"))

    def test_checkout_off_the_tag(self):
        with open(os.path.join(self.producer, "later"), "w") as f:
            f.write("x")
        git(self.producer, "add", "later")
        git(self.producer, "commit", "-q", "-m", "later")
        rc, doc = self.export()
        self.assertEqual((rc, doc["error"]["code"]), (1, "workspace.pin_mismatch"))

    def test_version_must_be_the_tag(self):
        git(self.producer, "tag", "-a", "-m", "v0.2.0", "v0.2.0")
        self.pin("v0.2.0")
        rc, doc = self.export()
        self.assertEqual((rc, doc["error"]["code"]), (1, "component.version_mismatch"))

    def test_invalid_export(self):
        os.remove(os.path.join(self.producer, "board", "export", "board.glb"))
        git(self.producer, "commit", "-q", "-am", "drop")
        git(self.producer, "tag", "-f", "-a", "-m", "v0.1.0", "v0.1.0")
        rc, doc = self.export()
        self.assertEqual((rc, doc["error"]["code"]), (1, "component.export_invalid"))


if __name__ == "__main__":
    unittest.main()
