"""odw parts and its part file sync (sync.py, odw parts sync): the command-line contract (command standard §5, §6), offline. Moved with the plugin
from hardware/'s contract test (HL-71).

Run from this folder: python3 -m unittest discover tests
"""
import glob
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

# Tests never inherit a hook's GIT_* variables (HL-64): under pre-commit, git exports GIT_DIR, GIT_INDEX_FILE and
# others, and a fixture's git would act on the repository being committed.
for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "bin", "odw-parts")
SUMMARY = re.search(r'name = "parts"\nsummary = "([^"]+)"', open(os.path.join(ROOT, "tools.toml")).read()).group(1)
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def run(*argv, env=None):
    return subprocess.run(list(argv), capture_output=True, text=True, cwd=ROOT, env={**ENV, **(env or {})},
                          stdin=subprocess.DEVNULL, timeout=120)


class Plugin(unittest.TestCase):
    def test_no_odapkit_name_is_left(self):  # removed in tools v0.5.20 (HL-119)
        self.assertEqual([f for f in os.listdir(os.path.join(ROOT, "bin")) if f.startswith("odapkit")], [])

    def test_help_first_line_is_front_tool_and_summary(self):
        r = run(TOOL, "--help")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines()[0], f"odw parts: {SUMMARY}")

    def test_unknown_flag_exits_2_with_a_code_a_hint_and_a_fix(self):
        r = run(TOOL, "--odw-no-such-flag")
        self.assertEqual(r.returncode, 2)
        self.assertRegex(r.stderr, r"error input\.invalid: .*\n  hint: .*\n  fix: ")

    def test_matrix_dry_run_names_the_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            cand = os.path.join(tmp, "c.toml")
            with open(cand, "w") as fh:
                fh.write('version = 1\n[matrix]\ntitle = "t"\ncolumns = ["soc"]\n'
                         '[[candidate]]\nmpn = "X1"\nquery = "X1"\n[candidate.attrs]\nsoc = "T/A"\n')
            r = run(TOOL, "matrix", cand, "--out", os.path.join(tmp, "out"), "--dry-run")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("would write", r.stderr)
            self.assertFalse(os.path.exists(os.path.join(tmp, "out")))


class PartsSync(unittest.TestCase):
    SCRIPT = [sys.executable, os.path.join(ROOT, "sync.py")]

    def test_help_exits_0_with_usage_on_stdout(self):
        r = run(*self.SCRIPT, "--help")
        self.assertEqual(r.returncode, 0)
        self.assertTrue(r.stdout.strip())

    def test_unknown_flag_exits_2(self):
        self.assertEqual(run(*self.SCRIPT, "--odw-no-such-flag").returncode, 2)

    def test_check_downloads_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = os.path.join(tmp, "manifest.toml")
            with open(manifest, "w") as f:
                f.write('[[file]]\nmpn = "X1"\nmanufacturer = "Acme"\nkind = "datasheet"\n'
                        'url = "https://example.invalid/x1.pdf"\n')
            r = run(*self.SCRIPT, manifest, "--check", "--json", env={"XDG_CACHE_HOME": os.path.join(tmp, "cache")})
            self.assertEqual(r.returncode, 1)
            self.assertEqual(json.loads(r.stdout)["items"][0]["status"], "missing")
            self.assertFalse(os.path.exists(os.path.join(tmp, "cache")))

    def manifest(self, tmp, body, sha=None):
        src = os.path.join(tmp, "x1.pdf")
        with open(src, "wb") as f:
            f.write(body)
        manifest = os.path.join(tmp, "manifest.toml")
        with open(manifest, "w") as f:
            f.write('[[file]]\nmpn = "X1/B"\nmanufacturer = "Acme Inc."\nkind = "datasheet"\n'
                    f'url = "{pathlib.Path(src).as_uri()}"\n' + (f'sha256 = "{sha}"\n' if sha else ""))
        return manifest, {"XDG_CACHE_HOME": os.path.join(tmp, "cache")}

    def test_sync_installs_a_verified_file_in_the_parts_cache(self):
        body = b"%PDF-1.7 x1\n"
        with tempfile.TemporaryDirectory() as tmp:
            manifest, env = self.manifest(tmp, body, hashlib.sha256(body).hexdigest())
            r = run(TOOL, "sync", manifest, "--json", env=env)
            self.assertEqual(r.returncode, 0, r.stderr)
            item = json.loads(r.stdout)["items"][0]
            self.assertEqual(item["status"], "downloaded")
            self.assertEqual(item["path"], os.path.join(tmp, "cache", "opendap", "parts", "Acme-Inc.", "X1-B", "x1.pdf"))
            self.assertEqual(json.loads(run(TOOL, "sync", manifest, "--json", env=env).stdout)["items"][0]["status"],
                             "cached")

    def test_sync_keeps_nothing_that_does_not_verify(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest, env = self.manifest(tmp, b"%PDF-1.7 x1\n", "0" * 64)
            r = run(*self.SCRIPT, manifest, "--json", env=env)
            self.assertEqual(r.returncode, 1)
            self.assertEqual(json.loads(r.stdout)["items"][0]["status"], "hash-mismatch")
            manifest, env = self.manifest(tmp, b"<html>moved</html>")
            r = run(*self.SCRIPT, manifest, "--json", env=env)
            self.assertEqual(r.returncode, 1)
            self.assertIn("not a PDF", json.loads(r.stdout)["items"][0]["error"])
            self.assertEqual(glob.glob(os.path.join(tmp, "cache", "**", "*.pdf*"), recursive=True), [])


    def test_sync_refuses_a_name_that_leaves_the_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = os.path.join(tmp, "manifest.toml")
            with open(manifest, "w") as f:
                f.write('[[file]]\nmpn = ".."\nmanufacturer = "Acme"\nkind = "datasheet"\n'
                        'url = "https://example.invalid/x1.pdf"\n')
            r = run(*self.SCRIPT, manifest, "--json", env={"XDG_CACHE_HOME": os.path.join(tmp, "cache")})
            self.assertEqual(r.returncode, 1)
            self.assertEqual(json.loads(r.stdout)["items"][0]["status"], "error")
            self.assertFalse(os.path.exists(os.path.join(tmp, "cache")))


class Manifest(unittest.TestCase):
    LEGACY = ('[[file]]\nmpn = "X1"\nmanufacturer = "Acme Corp"\nkind = "datasheet"\n'
              'url = "https://example.invalid/x1.pdf"\nredistributable = false\n')

    def write(self, tmp, text):
        path = os.path.join(tmp, "manifest.toml")
        with open(path, "w") as fh:
            fh.write(text)
        return path

    def test_check_fails_on_a_manifest_without_ids(self):  # negative control
        with tempfile.TemporaryDirectory() as tmp:
            r = run(TOOL, "manifest", "check", self.write(tmp, self.LEGACY))
            self.assertEqual(r.returncode, 1)
            self.assertIn("'id' is a required property", r.stderr)

    def test_ids_check_fails_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, self.LEGACY)
            r = run(TOOL, "manifest", "ids", path, "--check")
            self.assertEqual(r.returncode, 1)
            self.assertEqual(pathlib.Path(path).read_text(), self.LEGACY)

    def test_ids_write_then_check_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, self.LEGACY)
            self.assertEqual(run(TOOL, "manifest", "ids", path, "--write").returncode, 0)
            self.assertIn('id = "acme-corp/X1/datasheet"', pathlib.Path(path).read_text())
            r = run(TOOL, "manifest", "check", path)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(run(TOOL, "manifest", "ids", path, "--check").returncode, 0)

    def test_ids_prints_the_result_without_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, self.LEGACY)
            r = run(TOOL, "manifest", "ids", path)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn('schema = "opendap.part/v1"', r.stdout)
            self.assertEqual(pathlib.Path(path).read_text(), self.LEGACY)

    def test_check_json_is_a_check_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = run(TOOL, "manifest", "check", self.write(tmp, self.LEGACY), "--json")
            doc = json.loads(r.stdout)
            self.assertEqual(doc["schema"], "opendap.check-result/v1")
            self.assertEqual(doc["results"][0]["verdict"], "fail")

    def test_missing_jsonschema_is_tool_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            stub = os.path.join(tmp, "stub", "jsonschema")
            os.makedirs(stub)
            with open(os.path.join(stub, "__init__.py"), "w") as fh:
                fh.write('raise ModuleNotFoundError("No module named \'jsonschema\'", name="jsonschema")\n')
            r = run(TOOL, "manifest", "check", self.write(tmp, self.LEGACY),
                    env={"PYTHONPATH": os.path.join(tmp, "stub")})
            self.assertEqual(r.returncode, 2, r.stderr)
            self.assertRegex(r.stderr, r"error tool\.missing: .*jsonschema.*\n  hint: .*\n  fix: ")
            self.assertNotIn("Traceback", r.stderr)

    def test_unreadable_manifest_exits_2(self):
        r = run(TOOL, "manifest", "check", "/no/such/manifest.toml")
        self.assertEqual(r.returncode, 2)
        self.assertRegex(r.stderr, r"error manifest\.unreadable: ")


class PartRecordHook(unittest.TestCase):
    """The shared hook's entry, run as a consumer runs it: from a libs-like root outside this checkout."""
    HOOK = os.path.join(os.path.dirname(ROOT), "parts", "hooks", "part-record.sh")

    def libs(self, tmp, maker_id):
        os.makedirs(os.path.join(tmp, "parts"))
        os.makedirs(os.path.join(tmp, "kicad", "generator", "parts", "ecs"))
        with open(os.path.join(tmp, "kicad", "generator", "parts", "ecs", "X.toml"), "w") as fh:
            fh.write('[part]\nmanufacturer = "ECS Inc."\n')
        with open(os.path.join(tmp, "parts", "manifest.toml"), "w") as fh:
            fh.write(f'schema = "opendap.part/v1"\n\n[[file]]\nid = "{maker_id}/X/datasheet"\nmpn = "X"\n'
                     'manufacturer = "ECS Inc."\nkind = "datasheet"\nurl = ""\nredistributable = false\n')

    def hook(self, tmp):
        return subprocess.run([self.HOOK, "parts/manifest.toml"], capture_output=True, text=True, cwd=tmp,
                              env=ENV, stdin=subprocess.DEVNULL, timeout=300)

    def test_passes_outside_the_tools_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.libs(tmp, "ecs")
            r = self.hook(tmp)
            self.assertEqual(r.returncode, 0, r.stderr)

    def test_fails_on_a_key_that_is_not_the_library_key(self):  # negative control
        with tempfile.TemporaryDirectory() as tmp:
            self.libs(tmp, "ecs-inc")
            r = self.hook(tmp)
            self.assertEqual(r.returncode, 1, r.stderr)
            self.assertIn("the library key of 'ECS Inc.' is 'ecs'", r.stderr)


if __name__ == "__main__":
    unittest.main()
