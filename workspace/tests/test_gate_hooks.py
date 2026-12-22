"""The docs-check and requirement-ids hooks (WS-20): the docs and requirement gates, run from this checkout's engines."""
import os
import pathlib
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[2]
DOCS = ROOT / "workspace" / "hooks" / "docs-check.sh"
IDS = ROOT / "workspace" / "hooks" / "requirement-ids.sh"
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k != "PYTHONPATH"}

README = """# Requirements

| ID | Requirement | Priority | Status |
|---|---|---|---|
| ZZQ-001 | One. | must | active |
"""


def run(hook, cwd, *args):
    return subprocess.run([str(hook), *args], cwd=cwd, capture_output=True, text=True, env=ENV)


def test_docs_check_passes_a_clean_file_and_fails_a_broken_link(tmp_path):
    (tmp_path / "good.md").write_text("# Good\n\nPlain text.\n")
    (tmp_path / "bad.md").write_text("# Bad\n\nSee [the spec](missing/spec.md).\n")
    assert run(DOCS, tmp_path, "good.md").returncode == 0
    bad = run(DOCS, tmp_path, "bad.md")
    assert bad.returncode != 0 and "missing/spec.md" in bad.stdout + bad.stderr


def test_docs_check_with_no_files_passes(tmp_path):
    assert run(DOCS, tmp_path).returncode == 0


def workspace(tmp_path, spec):
    (tmp_path / "repos.tsv").write_text("path\trepository\npublic/a\to/a\n")
    (tmp_path / "id-prefixes.tsv").write_text("prefix\tpath\tnote\nZZQ\tpublic/a/docs/requirements\t\n")
    base = tmp_path / "public" / "a"
    (base / ".git").mkdir(parents=True)
    (base / "docs" / "requirements").mkdir(parents=True)
    (base / "docs" / "requirements" / "README.md").write_text(README)
    (base / "docs" / "spec.md").write_text(spec)
    return base


def test_requirement_ids_fail_on_an_unknown_citation(tmp_path):
    base = workspace(tmp_path, "Follows ZZQ-001.\n")
    assert run(IDS, base).returncode == 0
    (base / "docs" / "spec.md").write_text("Follows ZZQ-002.\n")
    bad = run(IDS, base)
    assert bad.returncode == 1 and "unknown requirement ZZQ-002" in bad.stderr


def test_requirement_ids_fail_on_an_unregistered_prefix(tmp_path):
    base = workspace(tmp_path, "Follows ZZQ-001.\n")
    (tmp_path / "id-prefixes.tsv").write_text("prefix\tpath\tnote\n")
    assert run(IDS, base).returncode == 1


def test_requirement_ids_skip_outside_a_workspace(tmp_path):
    ran = run(IDS, tmp_path)
    assert ran.returncode == 0 and "skipped" in ran.stderr
