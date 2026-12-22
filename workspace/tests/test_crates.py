"""odw crates check (RFC 0022): a crate's folder is its name, below its Cargo workspace's crate prefix."""
import json
import os
import pathlib
import subprocess

from odw import crates

ROOT = pathlib.Path(__file__).resolve().parents[2]
HOOK = ROOT / "workspace" / "hooks" / "crate-folders.sh"


def git(repo, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=env)


def repo(tmp_path, files):
    r = tmp_path / "r"
    for path, text in files.items():
        (r / path).parent.mkdir(parents=True, exist_ok=True)
        (r / path).write_text(text)
    git(r.parent, "init", "-q", str(r))
    git(r, "add", "-A")
    return r


WS = '[workspace]\nmembers = ["*"]\n[workspace.metadata.opendap]\ncrate-prefix = "{p}"\n'


def pkg(name):
    return f'[package]\nname = "{name}"\nversion = "0.1.0"\n'


def verdicts(r):
    return {(i.split(":")[0], v) for i, v, _, _ in crates.check(r)}


def test_crates_named_by_their_folders_pass(tmp_path):
    r = repo(tmp_path, {"Cargo.toml": WS.format(p="opendap-host"), "cli/Cargo.toml": pkg("opendap-host-cli"),
                        "transports/ssh/Cargo.toml": pkg("opendap-host-transports-ssh")})
    assert verdicts(r) == {("crates.in-place", "pass")}


def test_a_crate_at_the_workspace_root_is_the_prefix(tmp_path):
    r = repo(tmp_path, {"Cargo.toml": WS.format(p="odw") + pkg("odw")})
    assert verdicts(r) == {("crates.in-place", "pass")}


def test_a_nested_workspace_counts_from_its_own_folder(tmp_path):
    r = repo(tmp_path, {"workspace/Cargo.toml": WS.format(p="odw"), "workspace/dispatch/Cargo.toml": pkg("odw-dispatch")})
    assert verdicts(r) == {("crates.in-place", "pass")}


def test_a_crate_off_its_folder_fails_and_names_where_it_belongs(tmp_path):
    r = repo(tmp_path, {"Cargo.toml": WS.format(p="blackbird"), "system/opendap-forms/Cargo.toml": pkg("blackbird-ui-forms")})
    [(i, v, m, _)] = crates.check(r)
    assert (i.split(":")[0], v) == ("crates.off-folder", "fail")
    assert "puts it at ui/forms" in m


def test_a_kind_folder_fails_even_when_the_name_follows_it(tmp_path):
    r = repo(tmp_path, {"Cargo.toml": WS.format(p="opendap-host"), "crates/model/Cargo.toml": pkg("opendap-host-crates-model")})
    assert ("crates.kind-level", "fail") in verdicts(r)


def test_a_workspace_without_a_prefix_fails(tmp_path):
    r = repo(tmp_path, {"Cargo.toml": '[workspace]\nmembers = ["a"]\n', "a/Cargo.toml": pkg("a")})
    assert verdicts(r) == {("crates.no-prefix", "fail")}


def test_a_package_in_no_workspace_fails(tmp_path):
    r = repo(tmp_path, {"lonely/Cargo.toml": pkg("lonely")})
    assert verdicts(r) == {("crates.no-workspace", "fail")}


def test_a_name_with_another_prefix_says_so(tmp_path):
    r = repo(tmp_path, {"Cargo.toml": WS.format(p="blackbird"), "inject/Cargo.toml": pkg("odap-inject")})
    [(_, _, m, _)] = crates.check(r)
    assert "does not start with the workspace's prefix 'blackbird'" in m


def test_untracked_manifests_and_fixtures_are_not_read(tmp_path):
    r = repo(tmp_path, {"Cargo.toml": WS.format(p="p"), "a/Cargo.toml": pkg("p-a"),
                        "tests/fixtures/x/Cargo.toml": pkg("anything")})
    (r / "b").mkdir()
    (r / "b" / "Cargo.toml").write_text(pkg("wrong"))
    assert verdicts(r) == {("crates.in-place", "pass")}


def test_the_hook_runs_from_this_checkout_and_fails_on_a_misplaced_crate(tmp_path):
    good = repo(tmp_path, {"Cargo.toml": WS.format(p="p"), "a/Cargo.toml": pkg("p-a")})
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    ok = subprocess.run([str(HOOK)], cwd=good, capture_output=True, text=True, env=env)
    assert ok.returncode == 0, ok.stderr
    (good / "b").mkdir()
    (good / "b" / "Cargo.toml").write_text(pkg("p-c"))
    git(good, "add", "-A")
    bad = subprocess.run([str(HOOK)], cwd=good, capture_output=True, text=True, env=env)
    assert bad.returncode == 1 and "p-c is at b" in bad.stdout


def test_the_json_document_is_a_check_result(tmp_path):
    from odw import schemas
    r = repo(tmp_path, {"Cargo.toml": WS.format(p="p"), "a/Cargo.toml": pkg("p-b")})
    doc = crates.document(r, crates.check(r))
    json.dumps(doc)
    assert schemas.errors(doc, "check-result") == []


def test_the_hook_never_imports_from_the_checked_repository(tmp_path):
    """A repository's own json.py or odw/ package must not run in place of the engine (python -P, PYTHONPATH reset)."""
    r = repo(tmp_path, {"Cargo.toml": WS.format(p="p"), "a/Cargo.toml": pkg("p-a"),
                        "json.py": "raise SystemExit('hostile json.py imported')\n",
                        "odw/crates.py": "raise SystemExit('hostile odw.crates imported')\n"})
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["PYTHONPATH"] = "."
    ran = subprocess.run([str(HOOK)], cwd=r, capture_output=True, text=True, env=env)
    assert ran.returncode == 0 and "hostile" not in ran.stdout + ran.stderr, ran.stdout + ran.stderr


def test_every_plugin_running_a_module_keeps_the_current_folder_off_the_path():
    """odw <tool> runs from any folder: `python -m` would import that folder's modules first, so every plugin passes -P."""
    for plugin in ROOT.glob("*/bin/odw-*"):
        text = plugin.read_text(errors="replace")
        for line in text.splitlines():
            if " -m odw." in line and not line.lstrip().startswith("#"):
                assert " -P -m odw." in line, (plugin, line)
