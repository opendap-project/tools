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
