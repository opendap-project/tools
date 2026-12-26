"""The plugins are odw-<tool> (command standard §1). The odapkit-<tool> links HL-72 kept for one minor release, and
the odapkit alias, were removed in tools v0.5.20 (HL-119): no entry declares an odapkit name and no bin/ holds one."""
import os
import pathlib
import subprocess
import tomllib

import pytest
from clifixtures import by_name, repo

from odw import audit, cli_inventory

HOST = pathlib.Path(__file__).resolve().parents[1]
TOP = HOST.parent
FOLDERS = sorted(p.parent.name for p in TOP.glob("*/tools.toml"))
merged = pytest.mark.skipif(not (TOP / "core" / "tools.toml").is_file(), reason="not the merged tools root")


def tools():
    for folder in FOLDERS:
        for t in tomllib.loads((TOP / folder / "tools.toml").read_text())["tool"]:
            yield folder, t


@merged
def test_every_entry_is_an_odw_plugin_without_an_odapkit_name():
    for folder, t in tools():
        assert t["entry"] == f"bin/odw-{t['name']}", (folder, t["name"])
        assert not str(t.get("replaces", "")).startswith("odapkit"), (folder, t["name"])
        assert (TOP / folder / t["entry"]).is_file() and os.access(TOP / folder / t["entry"], os.X_OK)


@merged
def test_no_bin_keeps_the_odapkit_prefix():
    modes = cli_inventory.tracked_modes(TOP)
    stray = [p for p in modes if p.split("/")[0] in FOLDERS + ["host"] and "/bin/odapkit" in p]
    assert stray == []


@merged
@pytest.mark.parametrize("name", ["plan", "sync", "cli"])
def test_the_plugin_runs_and_its_help_names_odw(name):
    folder = next(d for d, t in tools() if t["name"] == name)
    r = subprocess.run([str(TOP / folder / "bin" / f"odw-{name}"), "--help"], capture_output=True, text=True,
                       env=audit.git_env(), stdin=subprocess.DEVNULL)
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[0].startswith(f"odw {name}: ")


def test_the_inventory_skips_links(tmp_path):
    """A link is another name for an executable the inventory already lists; its target is what is checked."""
    (tmp_path / "repos.tsv").write_text("path\trepository\npublic/tools\to/t\n")
    repo(tmp_path, "public/tools", {"bin/odw-x": ('#!/bin/sh\ncase "${1:-}" in --help) echo "odw x: x";; esac\n', 0o755)})
    top = tmp_path / "public/tools"
    (top / "bin/odapkit-x").symlink_to("odw-x")
    subprocess.run(["git", "add", "bin/odapkit-x"], cwd=top, check=True, env=audit.git_env())
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "link"], cwd=top, check=True,
                   env=audit.git_env())
    assert set(by_name(cli_inventory.inventory(tmp_path))) == {"odw-x"}


@merged
def test_generated_output_names_odw():
    """The CODEOWNERS banner and the sync markers name odw (HL-119); the markers odapkit wrote are still read."""
    from odw import owners, sync
    assert (TOP / ".github/CODEOWNERS").read_text().startswith(owners.BANNER)
    assert "odw sync" in owners.BANNER and "odapkit" not in owners.BANNER
    assert sync.BLOCK_MARKERS[0].startswith("# >>> odw sync") and sync.BLOCK_MARKERS[1] == "# <<< odw sync"
