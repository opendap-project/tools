"""no-fab-outputs (HL-36): the manifest's file pattern catches every generated fab output and nothing a design
keeps, and the hook rejects whatever pre-commit passes it.

Run from the repository root: uv run pytest workspace/tests/test_no_fab_outputs.py
"""
import os
import pathlib
import re
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
HOOK = ROOT / "workspace" / "hooks" / "no-fab-outputs.sh"
# Under a pre-commit hook git exports GIT_DIR and others; the tests must never act on the repository being committed.
for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]


def pattern():
    """The manifest's files pattern, read as test_hook_manifest reads it (no YAML library in the root project)."""
    block = (ROOT / ".pre-commit-hooks.yaml").read_text().split("- id: no-fab-outputs\n")[1].split("- id: ")[0]
    return re.compile(re.search(r"^\s+files: (.*)$", block, re.M)[1])


@pytest.mark.parametrize("path", [
    "board/fab/main-F_Cu.gbr", "board/fab/main-job.gbrjob", "board/fab/main.drl", "board/fab/main-PTH.drl",
    "board/fab/main.gtl", "board/fab/main.gbl", "board/fab/main.gts", "board/fab/main.gbo", "board/fab/main.gtp",
    "board/fab/main.gba", "board/fab/main.g2", "board/fab/main.g12", "board/fab/main.gm1",
    "board/fab/main-pos.csv", "board/fab/main-all-pos.csv", "board/fab/main-top-pos.csv",
    "board/fab/main-bottom-pos.csv",
])
def test_every_fab_output_is_caught(path):
    assert pattern().search(path), path


@pytest.mark.parametrize("path", [
    "board/main.kicad_pcb", "board/main.kicad_sch", "board/bom/lines.csv", "board/pos/README.md",
    "docs/positions.csv", "board/main.kicad_dru", "board/gerber-notes.md", "board/stackup.toml",
])
def test_design_files_pass(path):
    assert not pattern().search(path), path


def test_the_hook_rejects_what_it_is_given_and_passes_nothing():
    r = subprocess.run(["sh", str(HOOK), "board/fab/main.gtl", "board/fab/main-pos.csv"], capture_output=True,
                       text=True, stdin=subprocess.DEVNULL)
    assert r.returncode == 1
    assert "board/fab/main.gtl" in r.stderr and "board/fab/main-pos.csv" in r.stderr and "fab-package" in r.stderr
    r = subprocess.run(["sh", str(HOOK)], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert r.returncode == 0 and not r.stderr
