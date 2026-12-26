"""odw docs changelog: a component's CHANGELOG.md from tags, ADRs and spec versions."""
import subprocess

import pytest

from odw import changelog, docs


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args],
                   check=True, capture_output=True)


def write(repo, path, text):
    p = repo / path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


ADR = "# ADR {n}: {title}\n\n- **Status:** {status}\n- **Date:** 2026-10-2{n}\n\n## Context\n\nText.\n"
SPEC = "# Pinout\n\n- **Status:** Draft.\n- **Version:** {v}\n\nText.\n"  # v0.1.0's carries notes after it


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init", "-q", "-b", "main")
    write(tmp_path, "board/docs/adr/0001-soc.md", ADR.format(n=1, title="SoC", status="Accepted"))
    write(tmp_path, "board/docs/specs/pinout.md", SPEC.format(v="v1.0 (2026-10-21), with [notes](#notes)"))
    write(tmp_path, "case/docs/specs/x.md", "# X\n\n- **Status:** Draft.\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", "Board: first sheets")
    git(tmp_path, "tag", "v0.1.0")
    write(tmp_path, "board/docs/adr/0002-dac.md",
          ADR.format(n=2, title="DAC", status="Superseded by [ADR 0003](0003-x.md) on 2026-10-25."))
    write(tmp_path, "board/docs/specs/pinout.md", SPEC.format(v="1.1"))
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", "Board: the DAC ([notes](#notes))")
    write(tmp_path, "case/docs/specs/x.md", "# X\n\n- **Status:** Draft, revised.\n")
    git(tmp_path, "commit", "-q", "-am", "Case: revise")
    return tmp_path


def test_unreleased_lists_decisions_and_versions_not_commits(repo):
    text = changelog.render(repo / "board")
    unreleased = text.split("## Unreleased")[1].split("## v0.1.0")[0]
    assert "- ADR 0002: DAC (superseded by ADR 0003, 2026-10-22)" in unreleased
    assert "- Pinout: version 1.1 (was 1.0)" in unreleased
    assert "Board: the DAC" not in text  # enters with its tag


def test_release_lists_its_commits_adrs_and_versions(repo):
    git(repo, "tag", "v0.2.0")
    text = changelog.render(repo / "board")
    assert text.index("## v0.2.0") < text.index("## v0.1.0")  # newest first
    v2 = text.split("## v0.2.0")[1].split("## v0.1.0")[0]
    assert "- Board: the DAC (notes)" in v2 and "Case: revise" not in v2  # only commits touching the component
    assert "- ADR 0002: DAC" in v2
    v1 = text.split("## v0.1.0")[1]
    assert "- ADR 0001: SoC (accepted, 2026-10-21)" in v1 and "- Pinout: version 1.0" in v1
    assert "## Unreleased\n\nNo change." in text


def test_component_without_a_release_change_is_left_out(repo):
    git(repo, "tag", "v0.2.0")
    write(repo, "board/README.md", "# Board\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "Board: readme")
    git(repo, "tag", "v0.3.0")
    text = changelog.render(repo / "case")
    assert "## v0.3.0" not in text and "## v0.2.0" in text


def test_check_sees_a_stale_file(repo):
    board = repo / "board"
    assert not changelog.is_current(board)
    (board / "CHANGELOG.md").write_text(changelog.render(board))
    assert changelog.is_current(board)
    write(repo, "board/docs/adr/0003-x.md", ADR.format(n=3, title="X", status="Accepted"))
    assert not changelog.is_current(board)


def test_cli_writes_then_checks(repo, capsys):
    assert docs.main(["changelog", str(repo / "board"), "--check"]) == 1
    assert docs.main(["changelog", str(repo / "board")]) == 0
    assert docs.main(["changelog", str(repo / "board"), "--check"]) == 0


def test_write_refuses_a_link(repo, tmp_path_factory):
    other = tmp_path_factory.mktemp("elsewhere") / "target.md"
    other.write_text("keep\n")
    (repo / "board" / "CHANGELOG.md").symlink_to(other)
    with pytest.raises(ValueError):
        changelog.write(repo / "board")
    assert other.read_text() == "keep\n"


def test_a_linked_adr_is_not_read(repo, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside") / "secret.md"
    outside.write_text(ADR.format(n=9, title="Outside", status="Accepted"))
    (repo / "board/docs/adr/0009-outside.md").symlink_to(outside)
    assert "Outside" not in changelog.render(repo / "board")


def test_a_folder_without_docs_is_refused_not_reported_stale(repo, capsys):
    assert docs.main(["changelog", str(repo / "nowhere"), "--check"]) == 2
    assert docs.main(["changelog", str(repo / "board" / "docs" / "specs" / "pinout.md")]) == 2
    assert "input.invalid" in capsys.readouterr().err
    assert not (repo / "nowhere").exists()
