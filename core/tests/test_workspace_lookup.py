"""odw.workspace: the workspace a tool may trust, another repository's checkout in it, and a consumed pin."""
import os
import pathlib
import subprocess

import pytest

from odw import clikit, workspace


def ws_with(tmp_path, rows):
    (tmp_path / "repos.tsv").write_text("path\trepository\n" + "".join(f"{p}\topendap-project/{n}\n" for p, n in rows))
    return tmp_path


@pytest.fixture(autouse=True)
def no_overrides(monkeypatch):
    for k in [k for k in os.environ if k.startswith("ODAP_") and k.endswith("_DIR")]:
        monkeypatch.delenv(k)


def test_a_repos_tsv_someone_else_owns_is_no_workspace(tmp_path, monkeypatch):
    ws_with(tmp_path, [])
    assert workspace.root(tmp_path) == tmp_path
    monkeypatch.setattr(workspace, "_owned", lambda p: False)
    assert workspace.root(tmp_path) is None


def test_a_repository_is_its_row_or_its_variable(tmp_path, monkeypatch):
    ws = ws_with(tmp_path, [("public/libs", "libs")])
    (ws / "public/libs").mkdir(parents=True)
    assert workspace.repo_dir("libs", ws) == ws / "public/libs"
    assert workspace.repo_dir("nope", ws) is None
    monkeypatch.setenv("ODAP_LIBS_DIR", str(tmp_path / "elsewhere"))
    assert workspace.repo_dir("libs", ws) == tmp_path / "elsewhere"


def test_a_row_pointing_outside_the_workspace_is_refused(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (tmp_path / "outside").mkdir()
    ws_with(ws, [("../outside", "libs")])
    assert workspace.repo_dir("libs", ws) is None
    (ws / "public").mkdir()
    (ws / "public/libs").symlink_to(tmp_path / "outside")
    ws_with(ws, [("public/libs", "libs")])
    assert workspace.repo_dir("libs", ws) is None  # a symlink out of the workspace too


def test_consumed_pins_are_read_from_component_toml(tmp_path):
    (tmp_path / "component.toml").write_text('[consumes]\nlibs = "v0.3.13"\n')
    assert workspace.consumed(tmp_path / "component.toml") == {"libs": "v0.3.13"}
    assert workspace.consumed(tmp_path / "missing.toml") == {}


def _repo_at_tags(path, *tags):
    # No signing or hooks from the developer's global config (commit.gpgsign would wait for a key).
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    run = lambda *a: subprocess.run(["git", "-C", str(path), *a], check=True, capture_output=True, env=env)
    path.mkdir(parents=True)
    run("init", "-q")
    for t in tags:
        run("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", t)
        run("tag", t)


def test_a_pinned_checkout_must_be_at_its_tag(tmp_path):
    ws = ws_with(tmp_path, [("public/libs", "libs")])
    _repo_at_tags(ws / "public/libs", "v0.3.12", "v0.3.13")
    assert workspace.pinned_checkout("libs", "v0.3.13", ws) == ws / "public/libs"
    with pytest.raises(clikit.CliError) as e:
        workspace.pinned_checkout("libs", "v0.3.12", ws)
    assert e.value.code == "workspace.pin_mismatch" and "checkout v0.3.12" in e.value.fix
    with pytest.raises(clikit.CliError) as e:
        workspace.pinned_checkout("libs", "v9.9.9", ws)
    assert e.value.code == "workspace.pin_unknown" and "fetch --tags" in e.value.fix
    with pytest.raises(clikit.CliError) as e:
        workspace.pinned_checkout("hats", "v1", ws)
    assert e.value.code == "workspace.repo_not_found"
