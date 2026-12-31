"""odw manifest (HL-28): check validates the public and overlay manifests and the repos.tsv each generates;
render writes those files (--check reports, --dry-run says, neither writes)."""
import json
import pathlib
import shutil
import subprocess

from odw import manifest_cli, schemas

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "manifest" / "ws"
BIN = pathlib.Path(__file__).resolve().parents[1] / "bin" / "odw-manifest"


def copy(tmp_path):
    ws = tmp_path / "ws"
    shutil.copytree(FIXTURE, ws)
    return ws


def run(*args):
    r = subprocess.run([str(BIN), *args], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    return r.returncode, r.stdout, r.stderr


def verdicts(doc):
    assert schemas.errors(doc, "check-result") == []
    return {x["id"]: x["verdict"] for x in doc["results"]}


def test_the_fixture_passes(tmp_path):
    rc, out, _ = run("check", "--workspace", str(FIXTURE), "--json")
    assert rc == 0
    v = verdicts(json.loads(out))
    assert v["manifest.valid:manifest.toml"] == "pass"
    assert v["manifest.valid:private/overlay/manifest.toml"] == "pass"
    assert v["manifest.tsv:repos.tsv"] == "pass"


def test_a_private_repository_in_the_public_manifest_fails(tmp_path):
    ws = copy(tmp_path)
    with open(ws / "manifest.toml", "a") as f:
        f.write('\n[[repository]]\npath = "private/notes"\nrepository = "example-org/notes"\nvisibility = "private"\n')
    rc, out, err = run("check", "--workspace", str(ws), "--json")
    assert rc == 1
    assert any(k.startswith("manifest.invalid:manifest.toml") for k, v in verdicts(json.loads(out)).items()
               if v == "fail")
    assert "private in a public manifest" in err


def test_a_stale_repos_tsv_fails_and_render_writes_it(tmp_path):
    ws = copy(tmp_path)
    (ws / "repos.tsv").write_text("path\trepository\npublic/alpha\texample-org/alpha\n")
    assert run("check", "--workspace", str(ws))[0] == 1
    assert run("render", "--workspace", str(ws), "--check")[0] == 1
    rc, out, _ = run("render", "--workspace", str(ws), "--dry-run", "--json")
    assert rc == 0 and "would write" in out
    assert (ws / "repos.tsv").read_text().count("\n") == 2
    assert run("render", "--workspace", str(ws))[0] == 0
    assert (ws / "repos.tsv").read_text() == (FIXTURE / "repos.tsv").read_text()
    assert (ws / "private/overlay/repos.tsv").read_text() == \
        "path\trepository\nprivate/overlay\texample-org/overlay\nprivate/notes\texample-org/notes\n"
    assert run("check", "--workspace", str(ws))[0] == 0


def test_no_manifest_and_a_broken_one(tmp_path):
    (tmp_path / "e").mkdir()
    assert manifest_cli.check(tmp_path / "e")[0][1] == "fail"
    ws = copy(tmp_path)
    (ws / "manifest.toml").write_text('schema = "opendap.workspace-manifest/v1"\n[[repository]\n')
    rc, out, _ = run("check", "--workspace", str(ws), "--json")
    assert rc == 1
    assert "manifest.parse:manifest.toml" in verdicts(json.loads(out))


def test_usage_errors_exit_2():
    assert run("lint")[0] == 2
    assert run("check", "--no-such-flag")[0] == 2


def test_render_never_writes_through_a_link_or_from_a_manifest_with_problems(tmp_path):
    ws = copy(tmp_path)
    target = tmp_path / "elsewhere.txt"
    target.write_text("keep\n")
    (ws / "repos.tsv").unlink()
    (ws / "repos.tsv").symlink_to(target)
    assert run("render", "--workspace", str(ws))[0] == 1
    assert target.read_text() == "keep\n"
    ws2 = copy(tmp_path / "two")
    (ws2 / "repos.tsv").unlink()
    with open(ws2 / "manifest.toml", "a") as f:
        f.write('\n[[repository]]\npath = "public/x"\nrepository = "bad\\tname/x\\ny"\nvisibility = "public"\n')
    rc, _, err = run("render", "--workspace", str(ws2))
    assert rc == 1 and "has problems" in err
    assert not (ws2 / "repos.tsv").exists()
