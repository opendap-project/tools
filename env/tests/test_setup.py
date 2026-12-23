"""setup.sh: --help and an unknown flag answer without installing anything (command standard §5)."""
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
