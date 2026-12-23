"""The domains' unittest suites, collected by the root run, so `uv run pytest` runs every test of this root.

The domains' tests (electronics, parts, sim, measure, core/render…) are unittest-style and import their engine
from their own folder, so they run as their pre-commit hooks run them: `python3 -m unittest discover tests` in
the folder that holds `tests/`, one item per folder. Folders the root's pytest collects itself (testpaths) are
left to it. The pre-commit `odw-tests` hook deselects these (`-m "not suites"`): each domain has its own hook.
"""
import os
import pathlib
import subprocess
import sys
import tomllib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
# Suites whose engines import the engines dependency group (numpy, scipy, scikit-fem): pyproject.toml.
ENGINES = {"electronics/pcb/stackup"}


def suites(root=ROOT):
    """Every tracked folder with a tests/ of test_*.py files that the root's pytest does not collect."""
    collected = tomllib.loads((root / "pyproject.toml").read_text())["tool"]["pytest"]["ini_options"]["testpaths"]
    files = subprocess.run(["git", "ls-files", "-z", "*/tests/test_*.py"], cwd=root, capture_output=True,
                           text=True, check=True).stdout.split("\0")
    out = set()
    for f in filter(None, files):
        tests = pathlib.PurePosixPath(f).parent
        if tests.name != "tests" or "fixtures" in tests.parts:
            continue
        if any(str(tests) == p or str(tests).startswith(p + "/") for p in collected):
            continue
        out.add(str(tests.parent))
    return sorted(out)


def test_every_domain_suite_is_found():
    found = suites()
    assert "electronics/craft" in found and "core/render" in found
    assert not any(s.startswith("workspace") for s in found)  # pytest collects it


def base_python():
    """The interpreter the hooks use: `python3` on PATH without the venv (the hooks run outside it), which has
    neither the root's installed `odw`, which would shadow the helper lookup these suites test, nor less than
    what the hooks' suites import; the venv's base interpreter when PATH has none."""
    import shutil
    return shutil.which("python3", path=outside_venv()["PATH"]) or getattr(sys, "_base_executable", None) or sys.executable


def outside_venv():
    """The environment without the venv, so a `python3` a suite starts is the base one too."""
    env = {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "PYTHONHOME")}
    venv = os.environ.get("VIRTUAL_ENV") or sys.prefix
    env["PATH"] = os.pathsep.join(d for d in env.get("PATH", "").split(os.pathsep)
                                  if d and not d.startswith(str(venv)))
    return env


@pytest.mark.suites
@pytest.mark.parametrize("folder", suites())
def test_domain_suite(folder):
    if folder in ENGINES:  # their dependencies are the pinned engines group, as their plugins run them
        argv = ["uv", "run", "--quiet", "--locked", "--group", "engines", "--project", str(ROOT),
                "python", "-m", "unittest", "discover", "tests"]
    else:
        argv = [base_python(), "-m", "unittest", "discover", "tests"]
    r = subprocess.run(argv, cwd=ROOT / folder, env=outside_venv(), capture_output=True, text=True, timeout=900)
    assert r.returncode == 0, f"{folder}: python3 -m unittest discover tests\n{r.stdout[-4000:]}{r.stderr[-8000:]}"
