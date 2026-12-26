"""Shared by odw variant's test modules: the fixture paths, the command runner and small readers. Not a test module.

The fixture project tests/fixtures/variant/board is built by make_fixture.py; the KiCad classes skip without kicad-cli.
"""
import os
import subprocess
import sys

# Tests never inherit a hook's GIT_* variables (HL-64): under pre-commit, git exports GIT_DIR, GIT_INDEX_FILE and
# others, and a fixture's git would act on the repository being committed.
for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # electronics/ (HL-71)
sys.path.insert(0, os.path.join(ROOT, "variant"))
import kicad  # noqa: E402

FIX = os.path.join(ROOT, "variant", "tests", "fixtures", "variant")
BOARD = os.path.join(FIX, "board")
VARIANTS = os.path.join(BOARD, "variants")
TOOL = os.path.join(ROOT, "bin", "odw-variant")
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
HAS_KICAD = kicad.cli() is not None


def run(*args, cwd=ROOT):
    return subprocess.run([TOOL, *args], capture_output=True, text=True, cwd=cwd, env=ENV, timeout=900,
                          stdin=subprocess.DEVNULL)


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def codes(findings, level=None):
    return sorted({f["code"] for f in findings if level is None or f["level"] == level})
