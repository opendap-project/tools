"""odw license: REUSE lint plus each REUSE.toml annotation checked against the licensing policy as data."""
import json
import os
import pathlib
import subprocess
import sys

import pytest

from odw import license as lic

ROOT = pathlib.Path(__file__).resolve().parents[2]
FIX = ROOT / "workspace" / "tests" / "fixtures" / "license"
POLICY = FIX / "licensing.toml"
ENTRY = ROOT / "workspace" / "bin" / "odw-license"

OWN = "2026 The OpenDAP Project"


def annotation(path, spdx, holder=OWN):
    paths = json.dumps(path) if isinstance(path, list) else f'"{path}"'
    return (f'[[annotations]]\npath = {paths}\nprecedence = "aggregate"\n'
            f'SPDX-FileCopyrightText = "{holder}"\nSPDX-License-Identifier = "{spdx}"\n\n')


def repo(tmp_path, files):
    r = tmp_path / "r"
    for path, text in files.items():
        (r / path).parent.mkdir(parents=True, exist_ok=True)
        (r / path).write_text(text)
    return r


def verdicts(results):
    return sorted((i.split(":")[0], v) for i, v, _, _ in results)


def stub_reuse(tmp_path, compliant=True):
    """A `reuse` that prints a lint document: compliant, or with one missing license."""
    doc = {"summary": {"compliant": compliant},
           "non_compliant": {"missing_licenses": {} if compliant else {"MPL-2.0": ["a.rs"]}, "unused_licenses": []}}
    s = tmp_path / "reuse"
    s.write_text(f"#!/bin/sh\ncat <<'EOF'\n{json.dumps(doc)}\nEOF\n[ {0 if compliant else 1} = 0 ]\n")
    s.chmod(0o755)
    return s


def test_the_fixture_policy_is_the_workspace_policy_format():
    p = lic.load_policy(POLICY)
    assert {k["spdx"] for k in p["kind"]} == {"CERN-OHL-S-2.0", "CERN-OHL-W-2.0", "GPL-3.0-or-later", "MPL-2.0",
                                             "MIT", "CC-BY-SA-4.0", "CC-BY-4.0"}
    assert p["copyright"] == "The OpenDAP Project"


def test_annotations_in_policy_pass_and_third_party_is_reported(tmp_path):
    results = lic.check_annotations(FIX / "repo", lic.load_policy(POLICY))
    assert verdicts(results) == [("licensing.in-policy", "pass")] * 3 + [("licensing.third-party", "info")]


def test_a_license_outside_the_policy_fails(tmp_path):
    r = repo(tmp_path, {"REUSE.toml": "version = 1\n\n" + annotation("src/**", "Apache-2.0")})
    results = lic.check_annotations(r, lic.load_policy(POLICY))
    assert verdicts(results) == [("licensing.not-in-policy", "fail")]
    assert "Apache-2.0" in results[0][2] and results[0][3] == "REUSE.toml"


def test_a_path_that_always_holds_one_kind_must_carry_its_license(tmp_path):
    r = repo(tmp_path, {"REUSE.toml": "version = 1\n\n" + annotation(["README.md", "src/**"], "GPL-3.0-or-later")
                        + annotation("api/*.schema.json", "GPL-3.0-or-later") + annotation("*.schema.json", "MPL-2.0")})
    got = verdicts(lic.check_annotations(r, lic.load_policy(POLICY)))
    assert got == [("licensing.in-policy", "pass"), ("licensing.kind-mismatch", "fail"),
                   ("licensing.kind-mismatch", "fail")]


def test_nested_reuse_files_are_read_and_fixtures_skipped(tmp_path):
    r = repo(tmp_path, {"REUSE.toml": "version = 1\n\n" + annotation("**", "GPL-3.0-or-later"),
                        "sub/REUSE.toml": "version = 1\n\n" + annotation("**", "LicenseRef-Mine"),
                        "x/tests/fixtures/bad/REUSE.toml": "version = 1\n\n" + annotation("**", "Apache-2.0")})
    results = lic.check_annotations(r, lic.load_policy(POLICY))
    assert sorted((i.split(":")[0], v, p) for i, v, _, p in results) == [
        ("licensing.in-policy", "pass", "REUSE.toml"), ("licensing.not-in-policy", "fail", "sub/REUSE.toml")]


def test_an_expression_is_in_policy_only_when_every_license_is(tmp_path):
    r = repo(tmp_path, {"REUSE.toml": "version = 1\n\n" + annotation("a/**", "MIT OR GPL-3.0-or-later")
                        + annotation("b/**", "MIT OR Apache-2.0")})
    assert verdicts(lic.check_annotations(r, lic.load_policy(POLICY))) == [
        ("licensing.in-policy", "pass"), ("licensing.not-in-policy", "fail")]


def test_a_reuse_file_that_does_not_parse_fails(tmp_path):
    r = repo(tmp_path, {"REUSE.toml": "version = 1\n[[annotations]\n"})
    assert verdicts(lic.check_annotations(r, lic.load_policy(POLICY))) == [("licensing.unreadable", "fail")]


def test_an_invalid_policy_is_a_usage_error(tmp_path):
    bad = tmp_path / "licensing.toml"
    bad.write_text('schema = "opendap.licensing/v1"\ncopyright = "X"\n[[kind]]\nid = "a"\n')
    with pytest.raises(lic.clikit.CliError) as e:
        lic.load_policy(bad)
    assert e.value.code == "licensing.policy_invalid" and e.value.status == 2


def run(*args, env=None, cwd=None):
    e = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    e.update(env or {})
    return subprocess.run([sys.executable, "-P", "-m", "odw.license", *args], capture_output=True, text=True,
                          env=e, cwd=cwd or ROOT, stdin=subprocess.DEVNULL)


def test_check_json_is_a_check_result_with_the_lint(tmp_path):
    r = run("check", "--json", "--policy", str(POLICY), str(FIX / "repo"),
            env={"ODAP_REUSE": str(stub_reuse(tmp_path))})
    assert r.returncode == 0, r.stderr
    doc = json.loads(r.stdout)
    assert doc["schema"] == "opendap.check-result/v1" and doc["tool"]["name"] == "odw license check"
    assert ("licensing.reuse-lint", "pass") in {(x["id"], x["verdict"]) for x in doc["results"]}


def test_a_failing_lint_fails_the_check(tmp_path):
    r = run("check", "--json", "--policy", str(POLICY), str(FIX / "repo"),
            env={"ODAP_REUSE": str(stub_reuse(tmp_path, compliant=False))})
    assert r.returncode == 1
    lint = [x for x in json.loads(r.stdout)["results"] if x["id"] == "licensing.reuse-lint"][0]
    assert lint["verdict"] == "fail" and "missing_licenses" in lint["message"]


def test_policy_only_skips_the_lint(tmp_path):
    r = run("check", "--policy-only", "--json", "--policy", str(POLICY), str(FIX / "repo"),
            env={"ODAP_REUSE": str(tmp_path / "absent")})
    assert r.returncode == 0, r.stderr
    assert "licensing.reuse-lint" not in {x["id"] for x in json.loads(r.stdout)["results"]}


def test_a_missing_reuse_is_an_error_with_the_fix(tmp_path):
    r = run("check", "--policy", str(POLICY), str(FIX / "repo"), env={"ODAP_REUSE": str(tmp_path / "absent")})
    assert r.returncode == 2 and "licensing.reuse_not_found" in r.stderr and "setup.sh" in r.stderr


def test_the_policy_is_found_in_the_workspace_templates(tmp_path):
    ws = tmp_path / "ws"
    (ws / "templates").mkdir(parents=True)
    (ws / "templates" / "licensing.toml").write_text(POLICY.read_text())
    r = run("policy", "--json", env={"ODAP_WORKSPACE_DIR": str(ws)})
    assert r.returncode == 0, r.stderr
    doc = json.loads(r.stdout)
    assert doc["schema"] == "opendap.licensing/v1" and len(doc["kind"]) == 7


def test_policy_prints_the_table():
    r = run("policy", "--policy", str(POLICY))
    assert r.returncode == 0
    assert "| Content | SPDX identifier |" in r.stdout and "| Software | `GPL-3.0-or-later` |" in r.stdout


def test_no_policy_found_is_an_error(tmp_path):
    r = run("policy", env={"ODAP_WORKSPACE_DIR": str(tmp_path)})
    assert r.returncode == 2 and "licensing.policy_not_found" in r.stderr


def test_the_entry_point_runs_the_engine():
    r = subprocess.run([str(ENTRY), "--help"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert r.returncode == 0 and r.stdout.startswith("odw license: ")
