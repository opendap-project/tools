"""odw sync: an overlay's own template set (<overlay>/templates/sync.toml) for the repositories its list names."""
import subprocess

import pytest

from odw import audit, clikit, sync, sync_sets

BASE = """\
schema = "opendap.sync/v1"

[[file]]
template = "claude/settings.json"
target = ".claude/settings.json"
repos = ["public/*"]
when = "always"
"""

OVERLAY = """\
schema = "opendap.sync/v1"

[[file]]
template = "claude/settings.json"
target = ".claude/settings.json"
repos = ["*"]
exclude = ["private/plugins"]
when = "always"

[[file]]
template = "claude/settings-internal.json"
target = ".claude/settings.json"
repos = ["private/plugins"]
when = "always"

[[block]]
target = ".gitignore"
repos = ["private/*"]

[[block.fragment]]
template = "gitignore/common"

[[block.fragment]]
template = "gitignore/node"
when_tracked = ["package.json"]

[nested]
repos = ["private/*"]
names = [".gitignore"]
"""


def git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, env=audit.git_env(), capture_output=True)


def repo(path, files=None):
    path.mkdir(parents=True)
    for name, text in (files or {}).items():
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_text(text)
    git(path, "init", "-q")
    git(path, "add", "-A")


@pytest.fixture
def ows(tmp_path):
    """A workspace with one public repository, an overlay (private/ov) and two private repositories it lists."""
    (tmp_path / "repos.tsv").write_text("path\trepository\npublic/a\to/a\n")
    t = tmp_path / "templates"
    (t / "claude").mkdir(parents=True)
    (t / "gitignore").mkdir()
    (t / "claude" / "settings.json").write_text('{"public": true}\n')
    (t / "gitignore" / "common").write_text(".DS_Store\n")
    (t / "sync.toml").write_text(BASE)
    repo(tmp_path / "public/a", {".claude/settings.json": '{"public": true}\n'})
    ov = tmp_path / "private/ov"
    repo(ov, {"repos.tsv": "path\trepository\nprivate/ov\to/ov\nprivate/web\to/web\nprivate/plugins\to/plugins\n"})
    (ov / "templates/claude").mkdir(parents=True)
    (ov / "templates/gitignore").mkdir()
    (ov / "templates/claude/settings-internal.json").write_text('{"internal": true}\n')
    (ov / "templates/gitignore/node").write_text("node_modules/\n")
    (ov / "templates/sync.toml").write_text(OVERLAY)
    repo(tmp_path / "private/web", {"package.json": "{}\n", ".gitignore": "node_modules/\n.cache/\n"})
    repo(tmp_path / "private/plugins", {"README.md": "x\n"})
    return tmp_path


def states(ws):
    return sorted((d.repo, d.target, d.state) for d in sync.check(ws, ws / "templates") if ".git/hooks" not in d.target)


def test_the_overlay_set_is_found_from_its_list(ows):
    sets = sync_sets.sets(ows, ows / "templates")
    assert [s.dir for s in sets] == [ows / "templates", ows / "private/ov/templates"]
    assert sets[1].scope == frozenset({"private/ov", "private/web", "private/plugins"})


def test_overlay_drift_uses_its_own_templates_then_the_workspace_ones(ows):
    assert states(ows) == [("private/ov", ".claude/settings.json", "missing"),
                           ("private/ov", ".gitignore", "missing"),
                           ("private/plugins", ".claude/settings.json", "missing"),
                           ("private/plugins", ".gitignore", "missing"),
                           ("private/web", ".claude/settings.json", "missing"),
                           ("private/web", ".gitignore", "no-block")]


def test_apply_renders_the_overlay_set_and_keeps_the_repository_lines(ows):
    sync.apply(ows, ows / "templates")
    assert (ows / "private/web/.claude/settings.json").read_text() == '{"public": true}\n'
    assert (ows / "private/plugins/.claude/settings.json").read_text() == '{"internal": true}\n'
    web = (ows / "private/web/.gitignore").read_text()
    assert ".DS_Store" in web and web.count("node_modules/") == 1 and web.rstrip().endswith(".cache/")
    assert "node_modules" not in (ows / "private/plugins/.gitignore").read_text()
    assert states(ows) == []


def test_an_overlay_never_governs_a_repository_its_list_does_not_name(ows):
    (ows / "public/a/.claude/settings.json").write_text('{"edited": true}\n')
    found = [d for d in sync.check(ows, ows / "templates") if d.repo == "public/a"]
    assert [(d.target, d.state, d.template) for d in found] == [(".claude/settings.json", "differs",
                                                                 "claude/settings.json")]
    assert found[0].origin == ows / "templates/claude/settings.json"


def test_the_overlay_nested_table_checks_its_repositories(ows):
    sync.apply(ows, ows / "templates")
    (ows / "private/web/src").mkdir()
    (ows / "private/web/src/.gitignore").write_text("x\n")
    git(ows / "private/web", "add", "-A")
    assert states(ows) == [("private/web", "src/.gitignore", "nested")]


def test_no_overlay_templates_means_the_workspace_set_only(ows):
    (ows / "private/ov/templates/sync.toml").unlink()
    assert [s.dir for s in sync_sets.sets(ows, ows / "templates")] == [ows / "templates"]
    assert states(ows) == []


def test_a_list_this_user_does_not_own_is_not_an_overlay(ows, monkeypatch):
    monkeypatch.setattr(sync_sets, "_owned", lambda path: False)
    assert [s.dir for s in sync_sets.sets(ows, ows / "templates")] == [ows / "templates"]


def test_a_template_found_in_no_set_is_an_error(ows):
    (ows / "private/ov/templates/claude/settings-internal.json").unlink()
    with pytest.raises(clikit.CliError) as e:
        sync.check(ows, ows / "templates")
    assert e.value.code == "sync.invalid"
