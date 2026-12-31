"""odw init, odw update, odw status (HL-28) against local fixture remotes (file://, no network): what each clones,
fast-forwards, leaves alone and reports, through the bin/ entries as a fresh machine runs them."""
import json
import os
import pathlib
import shutil
import subprocess

import pytest

from odw import schemas

BIN = pathlib.Path(__file__).resolve().parents[1] / "bin"
SYSTEM_PY = pathlib.Path("/usr/bin/python3")


def clean_env(**extra):
    """No hook's GIT_* variables (the tools README's rule); a fixed identity; the fixture remotes' base."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.org", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@example.org", GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")
    env.update(extra)
    return env


def git(*args, cwd=None):
    return subprocess.run(["git", *args], cwd=cwd, env=clean_env(), check=True, capture_output=True,
                          text=True).stdout.strip()


def remote_repo(base, slug):
    """A bare repository at base/<slug>.git with one commit on main."""
    bare = base / f"{slug}.git"
    git("init", "-q", "--bare", "-b", "main", str(bare))
    work = base / "work" / slug
    git("clone", "-q", str(bare), str(work))
    (work / "README.md").write_text(f"{slug}\n")
    git("add", "README.md", cwd=work)
    git("commit", "-q", "-m", "first", cwd=work)
    git("push", "-q", "origin", "HEAD:main", cwd=work)
    return work


def push_commit(work, name):
    (work / name).write_text(name)
    git("add", name, cwd=work)
    git("commit", "-q", "-m", name, cwd=work)
    git("push", "-q", "origin", "HEAD:main", cwd=work)


MANIFEST = '''schema = "opendap.workspace-manifest/v1"

[overlay]
path = "private/overlay"
repository = "example-org/overlay"

[[repository]]
path = "public/alpha"
repository = "example-org/alpha"
visibility = "public"

[[repository]]
path = "public/beta"
repository = "example-org/beta"
visibility = "public"
'''
OVERLAY = '''schema = "opendap.workspace-manifest/v1"

[[repository]]
path = "private/overlay"
repository = "example-org/overlay"
visibility = "private"

[[repository]]
path = "private/notes"
repository = "example-org/notes"
visibility = "private"

[[repository]]
path = "private/secret"
repository = "example-org/secret"
visibility = "private"
'''


@pytest.fixture
def world(tmp_path):
    """Remotes alpha, beta, overlay (whose manifest lists notes and secret) and notes; secret is unreachable."""
    base = tmp_path / "remotes"
    works = {n: remote_repo(base, f"example-org/{n}") for n in ("alpha", "beta", "overlay", "notes")}
    (works["overlay"] / "manifest.toml").write_text(OVERLAY)
    git("add", "manifest.toml", cwd=works["overlay"])
    git("commit", "-q", "-m", "overlay manifest", cwd=works["overlay"])
    git("push", "-q", "origin", "HEAD:main", cwd=works["overlay"])
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "manifest.toml").write_text(MANIFEST)
    return ws, base, works


def odw(command, ws, base, *args, python=None):
    env = clean_env(ODAP_GIT_BASE=base.as_uri(), PATH=os.environ["PATH"])
    if python:
        env["PATH"] = f"{python.parent}:{env['PATH']}"
    r = subprocess.run([str(BIN / f"odw-{command}"), "--workspace", str(ws), *args], capture_output=True, text=True,
                       env=env, stdin=subprocess.DEVNULL, timeout=120)
    return r


def report(r, schema="workspace-clones"):
    doc = json.loads(r.stdout)
    assert schemas.errors(doc, schema) == []
    return {i["path"]: i for i in doc["items"]}


def test_init_clones_public_then_the_overlay_and_skips_what_it_cannot_reach(world):
    ws, base, _ = world
    r = odw("init", ws, base, "--json")
    assert r.returncode == 0, r.stderr
    items = report(r)
    assert {p: i["status"] for p, i in items.items()} == {
        "public/alpha": "cloned", "public/beta": "cloned", "private/overlay": "cloned", "private/notes": "cloned",
        "private/secret": "skipped"}
    assert items["private/secret"]["detail"] == "no access"
    assert (ws / "public/alpha/README.md").read_text() == "example-org/alpha\n"
    again = report(odw("init", ws, base, "--json"))
    assert {i["status"] for p, i in again.items() if p != "private/secret"} == {"present"}


def test_public_only_and_dry_run_change_nothing(world):
    ws, base, _ = world
    items = report(odw("init", ws, base, "--public-only", "--dry-run", "--json"))
    assert {p: i["status"] for p, i in items.items()} == {"public/alpha": "would-clone", "public/beta": "would-clone"}
    assert not (ws / "public").exists()


def test_a_folder_in_the_way_fails_init(world):
    ws, base, _ = world
    (ws / "public/alpha").mkdir(parents=True)
    (ws / "public/alpha/notes.txt").write_text("mine")
    r = odw("init", ws, base, "--public-only", "--json")
    assert r.returncode == 1
    assert report(r)["public/alpha"]["status"] == "occupied"
    assert "occupied" in r.stderr


def test_update_fast_forwards_clean_clones_and_leaves_the_others(world):
    ws, base, works = world
    assert odw("init", ws, base, "--public-only").returncode == 0
    push_commit(works["alpha"], "a2")
    push_commit(works["beta"], "b2")
    (ws / "public/beta/README.md").write_text("local edit\n")  # dirty: tracked change
    dry = report(odw("update", ws, base, "--public-only", "--dry-run", "--json"))
    assert dry["public/alpha"]["status"] == "current"  # as of the last fetch, and --dry-run fetches nothing
    r = odw("update", ws, base, "--public-only", "--json")
    assert r.returncode == 0, r.stderr
    items = report(r)
    assert items["public/alpha"]["status"] == "updated" and items["public/alpha"]["behind"] == 0
    assert (ws / "public/alpha/a2").is_file()
    assert items["public/beta"]["status"] == "dirty"
    assert (ws / "public/beta/README.md").read_text() == "local edit\n"
    assert not (ws / "public/beta/b2").exists()


def test_update_leaves_diverged_detached_and_missing_clones(world):
    ws, base, works = world
    odw("init", ws, base, "--public-only")
    push_commit(works["alpha"], "remote")
    (ws / "public/alpha/local").write_text("x")
    git("add", "local", cwd=ws / "public/alpha")
    git("commit", "-q", "-m", "local", cwd=ws / "public/alpha")
    shutil.rmtree(ws / "public/beta")
    items = report(odw("update", ws, base, "--public-only", "--json"))
    assert items["public/alpha"]["status"] == "diverged"
    assert (items["public/alpha"]["ahead"], items["public/alpha"]["behind"]) == (1, 1)
    assert items["public/beta"]["status"] == "missing"
    items = report(odw("update", ws, base, "--public-only", "--init", "--json"))
    assert items["public/beta"]["status"] == "cloned"
    git("checkout", "-q", "--detach", cwd=ws / "public/beta")
    assert report(odw("update", ws, base, "--public-only", "--json"))["public/beta"]["status"] == "detached"


def test_status_reports_branch_ahead_behind_and_dirty(world):
    ws, base, _ = world
    odw("init", ws, base, "--public-only")
    (ws / "public/alpha/x").write_text("x")
    git("add", "x", cwd=ws / "public/alpha")
    git("commit", "-q", "-m", "x", cwd=ws / "public/alpha")
    (ws / "public/beta/README.md").write_text("edit\n")
    r = odw("status", ws, base, "--json")
    assert r.returncode == 0
    items = report(r, "workspace-status")
    assert (items["public/alpha"]["branch"], items["public/alpha"]["ahead"], items["public/alpha"]["dirty"]) == \
        ("main", 1, False)
    assert items["public/beta"]["dirty"] is True
    assert items["private/overlay"]["status"] == "missing"
    text = odw("status", ws, base).stdout
    assert "public/beta" in text and "dirty" in text


def test_no_manifest_is_a_usage_error_with_a_code(tmp_path):
    r = odw("status", tmp_path, tmp_path, "--json")
    assert r.returncode == 2
    assert json.loads(r.stdout)["error"]["code"] == "manifest.not_found"


def test_an_invalid_manifest_is_refused_before_any_clone(world):
    ws, base, _ = world
    (ws / "manifest.toml").write_text(MANIFEST + '\n[[repository]]\npath = "private/x"\nrepository = "o/x"\n'
                                      'visibility = "private"\n')
    r = odw("init", ws, base, "--json")
    assert r.returncode == 2
    assert json.loads(r.stdout)["error"]["code"] == "manifest.invalid"
    assert not (ws / "public").exists()


@pytest.mark.skipif(not SYSTEM_PY.exists(), reason="no system python3")
def test_init_runs_on_the_system_python(world):
    """A fresh Mac has only /usr/bin/python3 (3.9, no tomllib) when bootstrap.sh runs odw init."""
    ws, base, _ = world
    assert "odw init: Clone every repository" in odw("init", ws, base, "--help", python=SYSTEM_PY).stdout
    r = odw("init", ws, base, "--json", python=SYSTEM_PY)
    assert r.returncode == 0, r.stderr
    assert report(r)["private/notes"]["status"] == "cloned"


def test_a_row_reached_through_a_link_is_left_alone(world, tmp_path):
    """A folder of the manifest that a link sends outside the workspace is never cloned into, nor reported on."""
    ws, base, _ = world
    outside = tmp_path / "outside"
    outside.mkdir()
    (ws / "public").symlink_to(outside)
    r = odw("init", ws, base, "--public-only", "--json")
    assert r.returncode == 1
    assert {i["status"] for i in report(r).values()} == {"occupied"}
    assert list(outside.iterdir()) == []
    assert {i["status"] for i in report(odw("status", ws, base, "--public-only", "--json"),
                                         "workspace-status").values()} == {"occupied"}


def test_credentials_in_a_remote_never_reach_the_report(world):
    from odw import clones
    assert clones.shown("cloned https://user:token@example.org/o/r.git") == "cloned https://example.org/o/r.git"
    assert clones.shown("file:///tmp/o/r.git") == "file:///tmp/o/r.git"
    ws, base, _ = world
    r = odw("init", ws, base, "--public-only", "--dry-run", "--json")
    assert "would-clone" in r.stdout


@pytest.mark.parametrize("text, want", [
    ("https://user:token@example.org/o/r.git", "https://example.org/o/r.git"),
    ("'https://tok@example.org/o/r.git'.", "'https://example.org/o/r.git'."),
    ("fatal: could not read from https://a@b@example.org/x", "fatal: could not read from https://example.org/x"),
    ("ssh://git@github.com/o/r.git", "ssh://github.com/o/r.git"),
    ("https://[::1/x", "https://[::1/x"),
])
def test_credentials_are_redacted_wherever_they_sit(text, want):
    from odw import clones
    assert clones.shown(text) == want


def test_a_path_through_a_link_or_a_git_folder_is_refused(tmp_path):
    from odw import clones
    (tmp_path / "public").mkdir()
    (tmp_path / "public/inner").symlink_to(tmp_path / "public")
    assert clones.contained(tmp_path, "public/a")
    assert not clones.contained(tmp_path, "public/inner/a")
    assert not clones.contained(tmp_path, "public/a/.GIT/hooks")
