"""odw sync --check: a per-folder copy of root config inside a public root is drift (HL-32)."""
import json
import subprocess

import pytest

from odw import audit, schemas, sync

MANIFEST = """\
schema = "opendap.sync/v1"

[nested]
repos = ["public/*"]
names = [".gitignore", ".gitattributes", "REUSE.toml", ".pre-commit-config.yaml", ".claude/"]

[[nested.allow]]
repos = ["public/t"]
paths = ["board/studies/**/.gitignore"]
reason = "each study ignores its own run outputs"
"""

ROOT_CONFIG = {".gitignore": "x\n", ".gitattributes": "* text=auto\n", "REUSE.toml": "version = 1\n",
               ".pre-commit-config.yaml": "repos: []\n", ".claude/settings.json": "{}\n"}


def git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, env=audit.git_env(), capture_output=True)


def make_repo(path, files):
    path.mkdir(parents=True)
    for name, text in files.items():
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_text(text)
    git(path, "init", "-q")
    git(path, "add", "-A")
    # pre-commit hooks installed, so only the nested copies are drift
    for kind in ("pre-commit",):
        (path / ".git/hooks" / kind).write_text("#!/bin/sh\n")


@pytest.fixture
def nws(tmp_path):
    (tmp_path / "repos.tsv").write_text("path\trepository\npublic/t\to/t\npublic/h\to/h\nprivate/p\to/p\n")
    (tmp_path / "templates").mkdir()
    (tmp_path / "templates/sync.toml").write_text(MANIFEST)
    make_repo(tmp_path / "public/t", {**ROOT_CONFIG, "board/REUSE.toml": "version = 1\n",
                                      "board/studies/a/.gitignore": "out/\n", "case/.gitignore": "*.tmp\n",
                                      "case/.claude/settings.json": "{}\n", "case/.claude/rules/x.md": "x\n",
                                      "product/.pre-commit-config.yaml": "repos: []\n",
                                      "product/.gitattributes": "*.step binary\n", "product/README.md": "# P\n"})
    make_repo(tmp_path / "public/h", dict(ROOT_CONFIG))
    make_repo(tmp_path / "private/p", {**ROOT_CONFIG, "sub/REUSE.toml": "version = 1\n"})
    return tmp_path


def nested(ws):
    return sorted((d.repo, d.target, d.state) for d in sync.check(ws, ws / "templates") if d.state == "nested")


def test_each_per_folder_copy_of_root_config_is_drift(nws):
    assert nested(nws) == [("public/t", "board/REUSE.toml", "nested"),
                           ("public/t", "case/.claude/", "nested"),
                           ("public/t", "case/.gitignore", "nested"),
                           ("public/t", "product/.gitattributes", "nested"),
                           ("public/t", "product/.pre-commit-config.yaml", "nested")]


def test_root_copies_allowed_paths_and_other_repos_are_not_reported(nws):
    found = nested(nws)
    assert not any(r == "public/h" for r, *_ in found)
    assert not any(t.startswith("board/studies/") for _, t, _ in found)
    assert not any(r.startswith("private/") for r, *_ in found)


def test_an_allow_entry_applies_only_to_its_repos(nws):
    (nws / "public/h/board/studies/a").mkdir(parents=True)
    (nws / "public/h/board/studies/a/.gitignore").write_text("out/\n")
    git(nws / "public/h", "add", "-A")
    assert ("public/h", "board/studies/a/.gitignore", "nested") in nested(nws)


def test_a_copy_deleted_in_the_working_tree_is_no_longer_reported(nws):
    (nws / "public/t/board/REUSE.toml").unlink()
    assert ("public/t", "board/REUSE.toml", "nested") not in nested(nws)


def test_an_untracked_copy_is_not_reported(nws):
    (nws / "public/h/scratch").mkdir()
    (nws / "public/h/scratch/.gitignore").write_text("*\n")
    assert not any(r == "public/h" for r, *_ in nested(nws))


def test_apply_writes_and_deletes_nothing_and_the_drift_stays(nws):
    changed = sync.apply(nws, nws / "templates")
    assert not any(d.state == "nested" for d in changed)
    assert (nws / "public/t/board/REUSE.toml").is_file()
    assert len(nested(nws)) == 5


def test_check_json_reports_each_copy_as_a_failed_result(nws, capsys):
    assert sync.main(["--workspace", str(nws), "--check", "--json"]) == 1
    doc = json.loads(capsys.readouterr().out)
    assert schemas.errors(doc, "check-result") == []
    rows = [r for r in doc["results"] if r["rule"] == "sync root config"]
    assert {r["id"] for r in rows} == {f"public/t/{t}" for _, t, _ in nested(nws)}
    assert {r["verdict"] for r in rows} == {"fail"}
    assert all("hoist it into the root" in r["message"] for r in rows)


def test_without_a_nested_table_nothing_is_checked(nws):
    (nws / "templates/sync.toml").write_text('schema = "opendap.sync/v1"\n')
    assert nested(nws) == []


def test_an_invalid_name_is_an_error_with_a_code(nws, capsys):
    (nws / "templates/sync.toml").write_text(MANIFEST.replace('".claude/"]', '".claude/", "LICENSES/"]'))
    # the same status as the other sync.invalid errors of sync.toml
    assert sync.main(["--workspace", str(nws), "--check", "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "sync.invalid"
