"""odw interface (odw.interfaces, HL-47): interface records (opendap.interface/v1), their profiles and their data."""
import json
import pathlib
import shutil
import subprocess
import sys

import pytest

from odw import interfaces, schemas

CORE = pathlib.Path(__file__).resolve().parents[1]
GOOD = CORE / "tests" / "fixtures" / "interfaces" / "good" / "demo-v1"


@pytest.fixture
def iface(tmp_path):
    return pathlib.Path(shutil.copytree(GOOD, tmp_path / "demo-v1"))


def edit(path, old, new):
    text = path.read_text()
    assert old in text, old
    path.write_text(text.replace(old, new))


def codes(folder):
    return sorted({p["code"] for p in interfaces.check(folder)})


def test_the_good_fixture_is_valid():
    assert interfaces.check(GOOD) == []


def test_a_profile_resolves_the_base_from_this_root():
    profile = json.loads((GOOD / "contacts.schema.json").read_text())
    assert schemas.errors_against({"schema": "opendap.demo-contacts/v1", "interface": "demo-v1",
                                   "revision": "1.0", "status": "draft", "contacts": ["GND"]}, profile) == []
    missing = schemas.errors_against({"schema": "opendap.demo-contacts/v1", "contacts": ["GND"]}, profile)
    assert any("'interface' is a required property" in e for e in missing)  # from $defs/data


@pytest.mark.parametrize("file, old, new, code", [
    ("interface.toml", 'id = "demo-v1"', 'id = "other"', "interface.record.id"),
    ("interface.toml", 'status = "draft"', 'status = "final"', "interface.record.schema"),
    ("interface.toml", 'file = "identity.schema.json"\nbase = "declaration"',
     'file = "identity.schema.json"\nbase = "declaration"\ndata = ["contacts.toml"]', "interface.record.schema"),
    ("interface.toml", 'file = "contacts.schema.json"', 'file = "absent.schema.json"', "interface.profile.missing"),
    ("contacts.schema.json", '"title": "opendap.demo-contacts/v1:', '"title": "demo contacts:', "interface.profile.name"),
    ("contacts.schema.json", '"schema": {"const": "opendap.demo-contacts/v1"}', '"schema": {"type": "string"}',
     "interface.profile.name"),
    ("contacts.schema.json", "#/$defs/data", "#/$defs/declaration", "interface.profile.base"),
    ("contacts.schema.json", '"unevaluatedProperties": false', '"unevaluatedProperties": true', "interface.profile.open"),
    ("contacts.schema.json", '"minItems": 1', '"minItems": "one"', "interface.profile.invalid"),
    ("contacts.toml", 'contacts = ["VBUS", "GND"]', "contacts = []", "interface.data.schema"),
    ("contacts.toml", 'status = "draft"', 'status = "draft"\ncolour = "red"', "interface.data.schema"),
    ("contacts.toml", 'revision = "1.0"', 'revision = "1.1"', "interface.data.identity"),
    ("contacts.toml", 'status = "draft"', 'status = "draft', "interface.data.invalid"),
])
def test_each_problem_has_its_code(iface, file, old, new, code):
    edit(iface / file, old, new)
    assert code in codes(iface)


def test_a_missing_data_file_and_record(iface, tmp_path):
    (iface / "contacts.toml").unlink()
    assert codes(iface) == ["interface.data.missing"]
    assert codes(tmp_path) == ["interface.not_found"]


def run(*args):
    return subprocess.run([sys.executable, "-P", "-m", "odw.interfaces", *map(str, args)], capture_output=True,
                          text=True, cwd=CORE.parent, env={"PYTHONPATH": str(CORE), "PATH": "/usr/bin:/bin"})


def test_cli_json_is_a_check_result(iface):
    r = run("check", GOOD, "--json")
    assert r.returncode == 0, r.stderr
    doc = json.loads(r.stdout)
    assert schemas.errors(doc, "check-result") == []
    edit(iface / "contacts.toml", 'revision = "1.0"', 'revision = "1.1"')
    r = run("check", iface, "--json")
    assert r.returncode == 1
    assert "interface.data.identity" in r.stderr
    assert schemas.errors(json.loads(r.stdout), "check-result") == []


def test_cli_usage(tmp_path):
    assert run("--help").returncode == 0
    assert run("check").returncode == 2
    r = run("check", tmp_path / "absent")
    assert r.returncode == 2 and "input.invalid" in r.stderr
