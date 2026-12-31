"""odw docs adr: an ADR's front matter (its header) against opendap.adr-front-matter/v1, and what a schema cannot see."""
import json
import os
import pathlib
import subprocess
import sys

import pytest

from odw import adr, docs

ACCEPTED = """\
# ADR 0001: Use the thing

- **Status:** Accepted
- **Date:** 2026-10-21

## Context

Why.

## Decision

The thing.
"""


@pytest.fixture
def folder(tmp_path):
    d = tmp_path / "docs" / "adr"
    d.mkdir(parents=True)
    (d / "0001-use-the-thing.md").write_text(ACCEPTED)
    return d


def write(folder, name, text):
    (folder / name).write_text(text)
    return folder / name


def rules(findings):
    return sorted({f.rule for f in findings})


def test_a_plain_accepted_adr_is_clean(folder):
    assert adr.check_folder(folder) == []


def test_status_with_prose_fails(folder):
    write(folder, "0001-use-the-thing.md", ACCEPTED.replace(
        "Accepted", "Accepted; its rail items are superseded by [ADR 0002](0002-x.md)."))
    assert rules(adr.check_folder(folder)) == ["adr-header"]


def test_dated_accepted_and_superseded_statuses_pass(folder):
    write(folder, "0001-use-the-thing.md", ACCEPTED.replace(
        "Accepted", "Superseded by [ADR 0002](0002-use-another.md) (2026-10-27)."))
    write(folder, "0002-use-another.md", ACCEPTED.replace("ADR 0001: Use the thing", "ADR 0002: Use another").replace(
        "- **Status:** Accepted", "- **Status:** Accepted (2026-10-27).\n- **Supersedes:** [ADR 0001](0001-use-the-thing.md)"))
    assert adr.check_folder(folder) == []


def test_unknown_and_agent_keys_fail(folder):
    write(folder, "0001-use-the-thing.md", ACCEPTED.replace(
        "- **Date:** 2026-10-21", "- **Date:** 2026-10-21\n- **Decided by:** someone\n- **Note (2026-10-24):** later"))
    found = adr.check_folder(folder)
    assert rules(found) == ["adr-header"]
    assert any("decided by" in f.message for f in found) and any("note (2026-10-24)" in f.message for f in found)


def test_notes_are_dated(folder):
    write(folder, "0001-use-the-thing.md", ACCEPTED.replace(
        "- **Date:** 2026-10-21", "- **Date:** 2026-10-21\n- **Notes:** the part changed"))
    assert rules(adr.check_folder(folder)) == ["adr-header"]
    write(folder, "0001-use-the-thing.md", ACCEPTED.replace(
        "- **Date:** 2026-10-21", "- **Date:** 2026-10-21\n- **Notes:** (2026-10-24) the part changed"))
    assert adr.check_folder(folder) == []


def test_amendment_section_in_the_body_fails(folder):
    write(folder, "0001-use-the-thing.md", ACCEPTED + "\n## Amendment 2026-10-25\n\nNow it is other.\n")
    assert rules(adr.check_folder(folder)) == ["adr-amendment-in-body"]


def test_title_number_must_match_the_file(folder):
    write(folder, "0001-use-the-thing.md", ACCEPTED.replace("ADR 0001:", "ADR 0003:"))
    assert rules(adr.check_folder(folder)) == ["adr-name"]


def test_amends_needs_amended_by_and_back(folder):
    amending = ACCEPTED.replace("ADR 0001: Use the thing", "ADR 0002: Change the thing").replace(
        "- **Date:** 2026-10-21", "- **Date:** 2026-10-24\n- **Amends:** [ADR 0001](0001-use-the-thing.md): its size")
    write(folder, "0002-change-the-thing.md", amending)
    found = adr.check_folder(folder)
    assert rules(found) == ["adr-reciprocal"] and "0001" in found[0].path
    write(folder, "0001-use-the-thing.md", ACCEPTED.replace(
        "- **Date:** 2026-10-21", "- **Date:** 2026-10-21\n- **Amended by:** [ADR 0002](0002-change-the-thing.md) (2026-10-24): its size"))
    assert adr.check_folder(folder) == []


def test_superseded_by_needs_supersedes(folder):
    write(folder, "0001-use-the-thing.md", ACCEPTED.replace(
        "Accepted", "Superseded by [ADR 0002](0002-use-another.md)"))
    write(folder, "0002-use-another.md", ACCEPTED.replace("ADR 0001: Use the thing", "ADR 0002: Use another"))
    found = adr.check_folder(folder)
    assert rules(found) == ["adr-reciprocal"] and "0002" in found[0].path


def test_links_to_other_components_are_not_followed(folder):
    write(folder, "0001-use-the-thing.md", ACCEPTED.replace(
        "Accepted", "Superseded by [t1 ADR 0001](../../../product/docs/adr/0001-x.md)"))
    assert adr.check_folder(folder) == []


def test_readme_and_other_files_are_skipped(folder):
    write(folder, "README.md", "# ADRs\n\nIndex.\n")
    assert adr.check_folder(folder) == []


def test_cli_text_and_json(folder, capsys):
    assert docs.main(["adr", str(folder)]) == 0
    write(folder, "0001-use-the-thing.md", ACCEPTED.replace("Accepted", "Accepted (revised later)"))
    assert docs.main(["adr", str(folder)]) == 1
    assert "adr-header" in capsys.readouterr().out
    assert docs.main(["adr", "--json", str(folder)]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["schema"] == "opendap.check-result/v1" and out["results"][0]["verdict"] == "fail"


def test_cli_rejects_a_path_that_is_not_an_adr_folder(tmp_path, capsys):
    assert docs.main(["adr", str(tmp_path / "missing")]) == 2


# The shared hook, run as a consumer runs it: from a repository outside this checkout, with a python3 on PATH that
# cannot import jsonschema (a consumer's interpreter is not this project's environment).
HOOK = pathlib.Path(__file__).resolve().parents[2] / "workspace" / "hooks" / "adr-front-matter.sh"
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def run_hook(tmp_path, *names):
    bare = tmp_path / "bin"
    bare.mkdir()
    (bare / "python3").write_text(f'#!/bin/sh\nexec "{sys.executable}" -I -S "$@"\n')  # -S: no site-packages
    (bare / "python3").chmod(0o755)
    env = {**ENV, "PATH": f"{bare}{os.pathsep}{ENV.get('PATH', '')}"}
    assert subprocess.run([str(bare / "python3"), "-c", "import jsonschema"], env=env,
                          capture_output=True).returncode != 0
    return subprocess.run([str(HOOK), *names], cwd=tmp_path, env=env, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=300)


def test_hook_passes_a_good_folder_outside_the_tools_root(tmp_path, folder):
    r = run_hook(tmp_path, "docs/adr/0001-use-the-thing.md")
    assert r.returncode == 0, r.stderr


def test_hook_fails_a_bad_adr(tmp_path, folder):  # negative control
    write(folder, "0002-bad.md", ACCEPTED.replace("Accepted", "Accepted, previously Draft").replace("0001", "0002"))
    r = run_hook(tmp_path, "docs/adr/0002-bad.md")
    assert r.returncode == 1, r.stderr
    assert "adr-header" in r.stdout + r.stderr
