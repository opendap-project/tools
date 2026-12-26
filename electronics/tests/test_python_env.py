"""The entry points run their Python engines with $ODAP_PYTHON, still reading the earlier name $ODAPKIT_PYTHON3
when it is the only one set, and python3 when neither is.

Run from electronics/: python3 -m unittest tests.test_python_env
"""
import os
import stat
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
# Under a pre-commit hook git exports GIT_DIR and others; the tests must never act on the repository being committed.
for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]

ENTRIES = (
    (os.path.join(ROOT, "pcb", "fab-package.sh"), ["--help"]),
    (os.path.join(ROOT, "bin", "odw-craft"), ["rules", "--help"]),
)


class PythonEnv(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.fakes = {}
        for name in ("new", "old"):
            path = os.path.join(self.tmp, f"python-{name}")
            with open(path, "w") as fh:
                fh.write(f"#!/bin/sh\necho {name}\n")
            os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
            self.fakes[name] = path

    def run_entry(self, entry, args, **env):
        base = {k: v for k, v in os.environ.items() if k not in ("ODAP_PYTHON", "ODAPKIT_PYTHON3")}
        return subprocess.run([entry, *args], capture_output=True, text=True, env={**base, **env})

    def test_odap_python_wins(self):
        for entry, args in ENTRIES:
            res = self.run_entry(entry, args, ODAP_PYTHON=self.fakes["new"], ODAPKIT_PYTHON3=self.fakes["old"])
            self.assertEqual(res.stdout.strip(), "new", entry)

    def test_earlier_name_still_read(self):
        for entry, args in ENTRIES:
            res = self.run_entry(entry, args, ODAPKIT_PYTHON3=self.fakes["old"])
            self.assertEqual(res.stdout.strip(), "old", entry)

    def test_python3_without_either(self):
        for entry, args in ENTRIES:
            res = self.run_entry(entry, args)
            self.assertEqual(res.returncode, 0, (entry, res.stderr))
            self.assertIn("usage", res.stdout.lower(), entry)


if __name__ == "__main__":
    unittest.main()
