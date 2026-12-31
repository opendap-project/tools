"""setup.sh: --help and an unknown flag answer without installing anything (command standard §5)."""
import json
import pathlib
import subprocess

SETUP = pathlib.Path(__file__).resolve().parents[1] / "setup.sh"


def test_help_prints_the_usage_and_installs_nothing():
    r = subprocess.run(["sh", str(SETUP), "--help"], capture_output=True, text=True, timeout=10)
    assert r.returncode == 0 and r.stdout.startswith("setup.sh: ") and "--check" in r.stdout
    assert "==" not in r.stdout  # no setup step ran


def test_an_unknown_flag_is_a_usage_error():
    r = subprocess.run(["sh", str(SETUP), "--nope"], capture_output=True, text=True, timeout=10)
    assert r.returncode == 2 and "unknown argument --nope" in r.stderr and r.stdout == ""


def test_check_takes_no_other_argument():
    r = subprocess.run(["sh", str(SETUP), "--check", "x"], capture_output=True, text=True, timeout=10)
    assert r.returncode == 2


def test_json_goes_with_check():
    r = subprocess.run(["sh", str(SETUP), "--json"], capture_output=True, text=True, timeout=10)
    assert r.returncode == 2 and "--check --json" in r.stderr


def test_check_json_is_a_check_result_whatever_this_host_has():
    from odw import schemas
    r = subprocess.run(["sh", str(SETUP), "--check", "--json"], capture_output=True, text=True, timeout=120)
    assert r.returncode in (0, 1)
    doc = json.loads(r.stdout)
    assert schemas.errors(doc, "check-result") == []
    assert (r.returncode == 1) == any(x["verdict"] == "fail" for x in doc["results"])


def host_dir(ws, env=None):
    """setup.sh's host_dir, run alone (no setup step) as if setup.sh sat at ws/public/tools/env/."""
    text = SETUP.read_text()
    start = text.index("mine() {")
    end = text.index("\n}\n", text.index("host_dir() {")) + 3
    here = ws / "public/tools/env"
    here.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(["sh", "-c", f'here="{here}"\n' + text[start:end] + "\nhost_dir"], capture_output=True,
                       text=True, timeout=10, env={"PATH": "/usr/bin:/bin", **(env or {})})
    return r.stdout.strip() or None


def test_the_host_row_comes_from_the_manifest_then_a_repos_tsv(tmp_path):
    """HL-28: the workspace manifest names the host checkout; a repos.tsv is read only where there is none."""
    assert host_dir(tmp_path) is None
    (tmp_path / "repos.tsv").write_text("path\trepository\npublic/old-host\topendap-project/host\n")
    assert host_dir(tmp_path) == f"{tmp_path}/public/old-host"
    (tmp_path / "manifest.toml").write_text(
        'schema = "opendap.workspace-manifest/v1"\n\n[[repository]]\npath = "public/tools"\n'
        'repository = "opendap-project/tools"\nvisibility = "public"\n\n[[repository]]\npath = "public/host"\n'
        'repository = "opendap-project/host"\nvisibility = "public"\n')
    assert host_dir(tmp_path) == f"{tmp_path}/public/host"
    assert host_dir(tmp_path, {"ODAP_HOST_DIR": "/elsewhere"}) == "/elsewhere"
    (tmp_path / "manifest.toml").write_text(
        'schema = "opendap.workspace-manifest/v1"\n\n[[repository]]\npath = "../host"\n'
        'repository = "opendap-project/host"\nvisibility = "public"\n')
    assert host_dir(tmp_path) is None  # a row that leaves the workspace names nothing
