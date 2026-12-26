"""odw variant catalog BLOCKS --check: catalog.load's findings for a blocks folder, with no variant.

Run from electronics/variant: python3 -m unittest discover tests -p test_catalog_cli.py
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # electronics/
TOOL = os.path.join(ROOT, "bin", "odw-variant")
BLOCKS = os.path.join(ROOT, "variant", "tests", "fixtures", "variant", "board", "blocks")
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def run(*args):
    return subprocess.run([TOOL, "catalog", *args], capture_output=True, text=True, cwd=ROOT, env=ENV,
                          timeout=120, stdin=subprocess.DEVNULL)


class CatalogCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.blocks = os.path.join(self.tmp, "blocks")
        shutil.copytree(BLOCKS, self.blocks)

    def write(self, name, text):
        with open(os.path.join(self.blocks, name), "w", encoding="utf-8") as f:
            f.write(text)

    def test_a_valid_folder_passes(self):
        r = run(self.blocks, "--check")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("4 blocks", r.stdout)

    def test_json_lists_the_blocks_and_no_findings(self):
        r = run(self.blocks, "--check", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        doc = json.loads(r.stdout)
        self.assertEqual(doc["schema"], "opendap.variant-catalog/v1")
        self.assertEqual(sorted(doc["blocks"]), ["blk.core", "blk.mem", "blk.radio", "blk.sensor"])
        self.assertEqual(doc["findings"], [])

    def test_a_bad_record_fails_with_its_finding(self):
        self.write("bad.toml", 'schema = "opendap.block/v1"\nid = "blk.bad"\ncolour = "red"\n')
        r = run(self.blocks, "--check", "--json")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        doc = json.loads(r.stdout)
        self.assertEqual([f["code"] for f in doc["findings"]], ["catalog.field-unknown"])
        self.assertTrue(doc["findings"][0]["where"].endswith("bad.toml"))

    def test_text_names_the_finding(self):
        self.write("dup.toml", 'schema = "opendap.block/v1"\nid = "blk.core"\n')
        r = run(self.blocks, "--check")
        self.assertEqual(r.returncode, 1)
        self.assertIn("catalog.duplicate", r.stdout)

    def test_an_empty_folder_is_an_error(self):
        empty = os.path.join(self.tmp, "empty")
        os.mkdir(empty)
        r = run(empty, "--check")
        self.assertEqual(r.returncode, 1)
        self.assertIn("catalog.empty", r.stdout)

    def test_a_missing_folder_is_a_usage_error(self):
        r = run(os.path.join(self.tmp, "nowhere"), "--check")
        self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()
