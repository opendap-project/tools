"""Tests for hooks/kicad-python-compat.py, the kicad-python-compat hook: the Python that KiCad's own interpreter runs
(every file that imports pcbnew and the repository's modules those import) stays within that interpreter's version.
Each case is a consumer repository in a temporary folder, the hook run from its root as pre-commit runs it, with a
stand-in for KiCad's Python; one case runs KiCad's own Python when it is installed. The hook definition is tested at
the root (workspace/tests/test_hook_manifest.py).

Run from electronics/: python3 -m unittest tests.test_kicad_python_compat
"""
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TOOL = os.path.join(ROOT, "hooks", "kicad-python-compat.py")
KICAD_PY = "/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3"
# Under a pre-commit hook git exports GIT_DIR and others; the tests must never act on the repository being committed.
for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]

# A stand-in for KiCad's Python: logs the files it is asked to compile and reports a syntax error in each file that
# holds the marker BAD_SYNTAX, as the hook's compile step expects ("path:line: message", exit 1).
FAKE = r'''#!/usr/bin/env python3
import os, sys
files = sys.argv[sys.argv.index("--") + 1:]
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write("\n".join(files) + "\n")
bad = [p for p in files if "BAD_SYNTAX" in open(p).read()]
for p in bad:
    print(f"{p}:1: invalid syntax")
sys.exit(1 if bad else 0)
'''

# The shape of the board study that broke (P-19): a pcbnew script, a package module it imports, and the module that
# one imports from the package by its package name.
ENGINE = {
    "study/escape.py": "import pcbnew\nfrom pkg import config\n",
    "study/pkg/__init__.py": "",
    "study/pkg/config.py": "from pkg import stacks\n",
    "study/pkg/stacks.py": "X = 1\n",
    "tools/build.py": "import tomllib\nimport subprocess\n",  # host Python; runs KiCad's by subprocess
}


class Hook(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = os.path.join(self.tmp.name, "repo")
        os.makedirs(self.repo)
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        self.log = os.path.join(self.tmp.name, "log")
        fake = os.path.join(self.tmp.name, "python3")
        with open(fake, "w") as f:
            f.write(FAKE)
        os.chmod(fake, 0o755)
        self.env = {**os.environ, "KICAD_PY": fake, "FAKE_LOG": self.log}

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, files):
        for rel, text in files.items():
            path = os.path.join(self.repo, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write(textwrap.dedent(text))
        subprocess.run(["git", "add", "-A"], cwd=self.repo, check=True)

    def run_hook(self, *files, env=None):
        return subprocess.run([sys.executable, TOOL, *files], cwd=self.repo, env=env or self.env,
                              capture_output=True, text=True)

    def compiled(self):
        if not os.path.exists(self.log):
            return None
        with open(self.log) as f:
            return sorted(x for x in f.read().splitlines() if x)

    def test_module_level_tomllib_in_the_closure_fails(self):
        self.write({**ENGINE, "study/pkg/stacks.py": "import tomllib\n"})
        r = self.run_hook("study/pkg/stacks.py")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("study/pkg/stacks.py:1: tomllib", r.stdout)
        self.assertNotIn("tools/build.py", r.stdout)  # not reached from a pcbnew file

    def test_module_reached_through_sys_path_is_in_the_closure(self):
        # The case that broke the T1 main board's build (t1 dfbbc15): the pcbnew script imports geometry beside it, and
        # geometry puts the repository's interfaces/ folder on sys.path and imports interfaces from there, whose
        # module-level tomllib KiCad's Python 3.9 does not have.
        self.write({
            "board/hardware/main-board/pcb/build.py": "import pcbnew\nimport geometry\n",
            "board/hardware/main-board/pcb/geometry.py": """\
                import os
                import sys

                sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), *[os.pardir] * 4, "interfaces"))
                import interfaces  # noqa: E402
                """,
            "interfaces/interfaces.py": "import pathlib\nimport tomllib\n",
        })
        r = self.run_hook("interfaces/interfaces.py")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("interfaces/interfaces.py:2: tomllib", r.stdout)

    def test_sys_path_forms(self):
        # The sys.path forms the consumer repositories use: module-level names, "..", pathlib parents and "/"
        files = {
            "a/b/run.py": """\
                import os
                import pathlib
                import sys

                import pcbnew

                HERE = os.path.dirname(os.path.abspath(__file__))
                ROOT = pathlib.Path(__file__).resolve().parents[2]
                sys.path.insert(0, os.path.join(HERE, "..", "lib"))
                sys.path.append(str(ROOT / "shared" / "pkg"))
                sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "other"))
                import one
                import two
                import three
                """,
            "a/lib/one.py": "X = 1\n",
            "shared/pkg/two.py": "X = 2\n",
            "a/other/three.py": "X = 3\n",
            "elsewhere/four.py": "import tomllib\n",  # not reached
        }
        self.write(files)
        r = self.run_hook()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.compiled(), ["a/b/run.py", "a/lib/one.py", "a/other/three.py", "shared/pkg/two.py"])

    def test_closure_is_what_kicads_python_compiles(self):
        self.write(ENGINE)
        r = self.run_hook("study/pkg/stacks.py")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.compiled(), ["study/escape.py", "study/pkg/__init__.py", "study/pkg/config.py",
                                           "study/pkg/stacks.py"])

    def test_lazy_or_guarded_tomllib_passes(self):
        self.write({**ENGINE, "study/pkg/stacks.py": """\
            try:
                import tomllib
            except ImportError:
                import tomli as tomllib


            def load():
                import tomllib
                return tomllib
            """})
        r = self.run_hook("study/pkg/stacks.py")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_runtime_union_annotation_fails_unless_postponed(self):
        bad = "def f(x: int | None) -> str | None:\n    y: int | None = None\n    return None\n"
        self.write({**ENGINE, "study/pkg/stacks.py": bad})
        r = self.run_hook("study/pkg/stacks.py")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("study/pkg/stacks.py:1: X | Y annotation", r.stdout)
        self.assertNotIn(":2:", r.stdout)  # a local variable's annotation is never evaluated
        self.write({**ENGINE, "study/pkg/stacks.py": "from __future__ import annotations\n" + bad})
        self.assertEqual(self.run_hook("study/pkg/stacks.py").returncode, 0)

    def test_syntax_kicads_python_refuses_fails(self):
        self.write({**ENGINE, "study/pkg/config.py": "from pkg import stacks\n# BAD_SYNTAX\n"})
        r = self.run_hook("study/pkg/config.py")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("study/pkg/config.py:1: invalid syntax", r.stdout)

    def test_files_outside_the_closure_are_not_checked(self):
        self.write({**ENGINE, "study/pkg/stacks.py": "import tomllib\n"})
        r = self.run_hook("tools/build.py")
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)
        self.assertIsNone(self.compiled())

    def test_no_files_checks_the_whole_closure(self):
        self.write({**ENGINE, "study/pkg/stacks.py": "import tomllib\n"})
        self.assertEqual(self.run_hook().returncode, 1)

    def test_without_kicad_the_compile_step_is_skipped(self):
        self.write(ENGINE)
        env = {**self.env, "KICAD_PY": os.path.join(self.tmp.name, "none"), "KICAD_APP": self.tmp.name}
        r = self.run_hook("study/pkg/stacks.py", env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("KiCad's Python not found", r.stderr)
        self.write({**ENGINE, "study/pkg/stacks.py": "import tomllib\n"})
        self.assertEqual(self.run_hook("study/pkg/stacks.py", env=env).returncode, 1)  # the source checks still run

    @unittest.skipUnless(os.access(KICAD_PY, os.X_OK), "KiCad is not installed")
    def test_kicads_own_python(self):
        version = subprocess.run([KICAD_PY, "-c", "import sys; print(sys.version_info[:2] < (3, 10))"],
                                 capture_output=True, text=True).stdout.strip()
        self.write({**ENGINE, "study/pkg/stacks.py": "match 1:\n    case 1:\n        pass\n"})
        env = {k: v for k, v in self.env.items() if k != "KICAD_PY"}
        r = self.run_hook("study/pkg/stacks.py", env=env)
        self.assertEqual(r.returncode, 1 if version == "True" else 0, r.stdout + r.stderr)
        self.write(ENGINE)
        self.assertEqual(self.run_hook("study/pkg/stacks.py", env=env).returncode, 0)


if __name__ == "__main__":
    unittest.main()
