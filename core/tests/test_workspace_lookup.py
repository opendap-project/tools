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
    monkeypatch.setattr(workspace.clikit, "owned", lambda p: False)  # the lookup is odw.clikit's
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
        workspace.pinned_checkout("libs", "v9.9.9", ws)
    assert e.value.code == "workspace.pin_unknown" and "fetch --tags" in e.value.fix
    with pytest.raises(clikit.CliError) as e:
        workspace.pinned_checkout("hats", "v1", ws)
    assert e.value.code == "workspace.repo_not_found"


def test_a_checkout_past_the_tag_is_read_through_a_pinned_worktree(tmp_path):
    ws = ws_with(tmp_path, [("public/libs", "libs")])
    _repo_at_tags(ws / "public/libs", "v0.3.12", "v0.3.13")
    got = workspace.pinned_checkout("libs", "v0.3.12", ws)
    assert got == ws / ".state/pins/libs@v0.3.12"
    head = lambda p: subprocess.run(["git", "-C", str(p), "rev-parse", "HEAD"], capture_output=True, text=True).stdout
    tag = subprocess.run(["git", "-C", str(ws / "public/libs"), "rev-parse", "v0.3.12^{commit}"],
                         capture_output=True, text=True).stdout
    assert head(got) == tag and head(ws / "public/libs") != tag   # the working copy is left where it was
    assert workspace.pinned_checkout("libs", "v0.3.12", ws) == got  # made once, then reused


def test_a_checkout_the_caller_names_must_be_at_the_tag(tmp_path, monkeypatch):
    ws = ws_with(tmp_path, [])
    _repo_at_tags(tmp_path / "libs", "v0.3.12", "v0.3.13")
    monkeypatch.setenv("ODAP_LIBS_DIR", str(tmp_path / "libs"))
    with pytest.raises(clikit.CliError) as e:
        workspace.pinned_checkout("libs", "v0.3.12", ws)
    assert e.value.code == "workspace.pin_mismatch" and "checkout v0.3.12" in e.value.fix
    assert not (ws / ".state").exists()


def test_no_pinned_worktree_through_a_linked_state_folder(tmp_path):
    (tmp_path / "ws").mkdir()
    ws = ws_with(tmp_path / "ws", [("public/libs", "libs")])
    _repo_at_tags(ws / "public/libs", "v0.3.12", "v0.3.13")
    (tmp_path / "elsewhere").mkdir()
    (ws / ".state").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(clikit.CliError) as e:
        workspace.pinned_checkout("libs", "v0.3.12", ws)
    assert e.value.code == "workspace.pin_mismatch"
    assert not any((tmp_path / "elsewhere").iterdir())



@pytest.mark.parametrize("tag", ["../../x", "v1/../../x", "-x", "v1..v2", "v1^", ""])
def test_a_pin_that_is_not_a_plain_tag_is_refused(tmp_path, tag):
    ws = ws_with(tmp_path, [("public/libs", "libs")])
    _repo_at_tags(ws / "public/libs", "v1", "v2")
    with pytest.raises(clikit.CliError) as e:
        workspace.pinned_checkout("libs", tag, ws)
    assert e.value.code == "workspace.pin_invalid"
    assert not (ws / ".state").exists()


def test_rows_read_the_public_list_then_each_overlay(tmp_path):
    ws = ws_with(tmp_path, [("public/libs", "libs"), ("public/tools", "tools")])
    (tmp_path / "private/overlay").mkdir(parents=True)
    (tmp_path / "private/overlay/repos.tsv").write_text(
        "path\trepository\nprivate/notes\topendap-project/notes\n\nbroken-row\n")
    rows = workspace.rows(ws)
    assert [(r.path, r.repository, r.name) for r in rows] == [
        ("public/libs", "opendap-project/libs", "libs"), ("public/tools", "opendap-project/tools", "tools"),
        ("private/notes", "opendap-project/notes", "notes")]
    assert rows[2].source == tmp_path / "private/overlay/repos.tsv"
    assert [r.name for r in workspace.rows(ws, overlays_only=True)] == ["notes"]
    assert workspace.lists(tmp_path / "nowhere") == []


def test_a_private_repository_is_its_overlay_row(tmp_path, monkeypatch):
    ws = ws_with(tmp_path, [("public/libs", "libs")])
    (ws / "private/overlay").mkdir(parents=True)
    (ws / "private/notes").mkdir()
    (ws / "private/overlay/repos.tsv").write_text("path\trepository\nprivate/notes\topendap-project/notes\n")
    assert workspace.repo_dir("notes", ws) == ws / "private/notes"
    owner = workspace._owned
    monkeypatch.setattr(workspace, "_owned", lambda p: p.parent == ws and owner(p))
    assert workspace.repo_dir("notes", ws) is None  # an overlay list someone else wrote names nothing
    assert workspace.repo_dir("libs", ws) is None  # (no public folder here either)


def test_a_public_clone_s_list_or_an_overlay_shadowing_a_public_row_names_nothing(tmp_path):
    ws = ws_with(tmp_path, [("public/hats", "hats"), ("public/libs", "libs")])
    for d in ("public/hats", "private/overlay", "evil", "private/notes"):
        (ws / d).mkdir(parents=True, exist_ok=True)
    (ws / "public/hats/repos.tsv").write_text("path\trepository\nprivate/notes\topendap-project/notes\n")
    assert workspace.repo_dir("notes", ws) is None  # a public clone's file is someone else's text
    (ws / "private/overlay/repos.tsv").write_text("path\trepository\nevil\topendap-project/libs\n")
    assert workspace.repo_dir("libs", ws) is None  # the public row names libs (missing here): no stand-in


def test_a_linked_repos_tsv_is_no_workspace_even_to_a_file_this_user_owns(tmp_path):
    (tmp_path / "mine").mkdir()
    mine = ws_with(tmp_path / "mine", [])
    other = tmp_path / "other"
    other.mkdir()
    (other / "repos.tsv").symlink_to(mine / "repos.tsv")
    assert workspace.root(mine) == mine
    assert workspace.root(other) is None


def manifest_with(folder, rows, visibility="public", overlay=None):
    text = 'schema = "opendap.workspace-manifest/v1"\n'
    if overlay:
        text += f'\n[overlay]\npath = "{overlay}"\nrepository = "opendap-project/{overlay.split("/")[-1]}"\n'
    text += "".join(f'\n[[repository]]\npath = "{p}"\nrepository = "opendap-project/{n}"\nvisibility = "{visibility}"\n'
                    for p, n in rows)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "manifest.toml").write_text(text)
    return folder


def test_the_manifest_is_the_workspace_and_comes_before_a_repos_tsv(tmp_path):
    ws = manifest_with(tmp_path, [("public/libs", "libs")])
    (ws / "repos.tsv").write_text("path\trepository\npublic/other\topendap-project/libs\n")
    (ws / "public/libs/parts").mkdir(parents=True)
    (ws / "public/other").mkdir(parents=True)
    assert workspace.root(ws / "public/libs/parts") == ws
    assert workspace.public_list(ws) == ws / "manifest.toml"
    assert workspace.repo_dir("libs", ws) == ws / "public/libs"
    assert [(r.path, r.visibility) for r in workspace.rows(ws)] == [("public/libs", "public")]


def test_another_manifest_toml_never_makes_a_workspace(tmp_path):
    ws = manifest_with(tmp_path, [("public/libs", "libs")])
    (ws / "public/libs/parts").mkdir(parents=True)
    (ws / "public/libs/parts/manifest.toml").write_text('schema = "opendap.part/v1"\n')
    (ws / "public/devkit").mkdir(parents=True)
    (ws / "public/devkit/manifest.toml").write_text('schema = "opendap.devkit/v1"\n')
    assert workspace.root(ws / "public/libs/parts") == ws
    assert workspace.lists(ws) == [ws / "manifest.toml"]


def test_an_overlay_manifest_names_its_private_repositories(tmp_path):
    ws = manifest_with(tmp_path, [("public/libs", "libs")], overlay="private/overlay")
    manifest_with(ws / "private/overlay", [("private/overlay", "overlay"), ("private/notes", "notes")], "private")
    (ws / "private/notes").mkdir()
    assert workspace.repo_dir("notes", ws) == ws / "private/notes"
    assert [r.name for r in workspace.rows(ws, overlays_only=True)] == ["overlay", "notes"]
    assert {r.visibility for r in workspace.rows(ws, overlays_only=True)} == {"private"}


def test_a_manifest_someone_else_owns_is_no_workspace(tmp_path, monkeypatch):
    ws = manifest_with(tmp_path, [])
    monkeypatch.setattr(workspace.clikit, "owned", lambda p: False)
    assert workspace.root(ws) is None
