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


def test_a_subject_renders_literally(repo):
    """Markdown characters of a commit subject are escaped: `*`, `_`, backticks and backslashes show as typed."""
    write(repo, "board/docs/specs/pinout.md", SPEC.format(v="1.2"))
    git(repo, "commit", "-q", "-am", r"Bus names: org.opendap.* to cc.opendap.Blackbird.* in a_b_c `odw` and C:\x ([notes](#n))")
    git(repo, "tag", "v0.2.0")
    text = changelog.render(repo / "board")
    assert r"- Bus names: org.opendap.\* to cc.opendap.Blackbird.\* in a\_b\_c \`odw\` and C:\\x (notes)" in text
    shutil = pytest.importorskip("shutil")
    lint = shutil.which("markdownlint-cli2")
    if lint:
        (repo / "board" / "CHANGELOG.md").write_text(text)
        r = subprocess.run([lint, str(repo / "board" / "CHANGELOG.md")], capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr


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


def _release(repo, tag, msg):
    git(repo, "add", "-A", ".")
    git(repo, "commit", "-q", "-m", msg)
    git(repo, "tag", tag)


def _specs(text, tag):
    return text.split(f"## {tag}")[1].split("\n## ")[0]


# a spec's body: git pairs a rename by content (50 % similar by default), as with any real spec
BODY = "".join(f"\n## {i}. Layer L{i}\n\nCopper, dielectric and the rules that apply to layer {i}.\n" for i in range(1, 7))


@pytest.fixture
def specs(tmp_path):
    """Three specs at v0.1.0 (pinout, stackup, bom); each meets one fate in v0.2.0 and v0.3.0."""
    git(tmp_path, "init", "-q", "-b", "main")
    write(tmp_path, "board/docs/specs/pinout-v1.md", SPEC.format(v="1.0"))
    write(tmp_path, "board/docs/specs/stackup-v3.md", "# Stackup v3\n\n- **Status:** Draft.\n- **Version:** 3.0\n" + BODY)
    write(tmp_path, "board/docs/specs/bom.md", "# BOM\n\n- **Status:** Draft.\n- **Version:** 1.0\n")
    _release(tmp_path, "v0.1.0", "Board: specs")
    return tmp_path


def test_a_renamed_spec_keeps_its_previous_version(specs):
    git(specs, "mv", "board/docs/specs/pinout-v1.md", "board/docs/specs/pinout.md")
    write(specs, "board/docs/specs/pinout.md", SPEC.format(v="1.1"))
    _release(specs, "v0.2.0", "Board: pinout without its version in the name")
    assert "- Pinout: version 1.1 (was 1.0)" in _specs(changelog.render(specs / "board"), "v0.2.0")


def test_a_renamed_and_retitled_spec_keeps_it_and_shows_the_new_title(specs):
    git(specs, "mv", "board/docs/specs/stackup-v3.md", "board/docs/specs/stackup.md")
    write(specs, "board/docs/specs/stackup.md",
          "# Stackup of the board\n\n- **Status:** Draft.\n- **Version:** 3.1\n" + BODY)
    _release(specs, "v0.2.0", "Board: stackup renamed and retitled")
    v2 = _specs(changelog.render(specs / "board"), "v0.2.0")
    assert "- Stackup of the board: version 3.1 (was 3.0)" in v2 and "Stackup v3" not in v2


def test_a_staged_rename_counts_in_unreleased(specs):
    git(specs, "mv", "board/docs/specs/pinout-v1.md", "board/docs/specs/pinout.md")
    write(specs, "board/docs/specs/pinout.md", SPEC.format(v="1.2"))
    git(specs, "add", "board/docs/specs/pinout.md")
    assert "- Pinout: version 1.2 (was 1.0)" in _specs(changelog.render(specs / "board"), "Unreleased")


def test_a_spec_deleted_then_added_again_is_not_linked(specs):
    git(specs, "rm", "-q", "board/docs/specs/bom.md")
    _release(specs, "v0.2.0", "Board: BOM withdrawn")
    write(specs, "board/docs/specs/bom.md", "# BOM\n\n- **Status:** Draft.\n- **Version:** 2.0\n")
    _release(specs, "v0.3.0", "Board: a new BOM")
    v3 = _specs(changelog.render(specs / "board"), "v0.3.0")
    assert "- BOM: version 2.0\n" in v3 and "was" not in v3


def test_a_rename_then_a_rewrite_in_one_release_keeps_the_version(specs):
    git(specs, "mv", "board/docs/specs/pinout-v1.md", "board/docs/specs/pinout.md")
    git(specs, "commit", "-q", "-m", "Board: pinout renamed")
    write(specs, "board/docs/specs/pinout.md", "# Pinout\n\n- **Status:** Rewritten.\n- **Version:** 1.4\n\nAll new.\n")
    _release(specs, "v0.2.0", "Board: pinout rewritten")  # end to end the two files share too little to pair
    assert "- Pinout: version 1.4 (was 1.0)" in _specs(changelog.render(specs / "board"), "v0.2.0")


def test_a_rename_chain_broken_by_a_deletion_does_not_link(specs):
    git(specs, "mv", "board/docs/specs/pinout-v1.md", "board/docs/specs/pinout.md")
    git(specs, "commit", "-q", "-m", "Board: pinout renamed")
    git(specs, "rm", "-q", "board/docs/specs/pinout.md")
    git(specs, "commit", "-q", "-m", "Board: pinout withdrawn")
    write(specs, "board/docs/specs/pinout.md", "# Pinout\n\n- **Status:** New.\n- **Version:** 2.0\n\nOther.\n")
    _release(specs, "v0.2.0", "Board: a new pinout")
    v2 = _specs(changelog.render(specs / "board"), "v0.2.0")
    assert "- Pinout: version 2.0\n" in v2 and "was" not in v2


def test_the_root_is_named_after_the_repository_not_the_checkout(repo, tmp_path_factory):
    write(repo, "docs/adr/0001-x.md", ADR.format(n=1, title="X", status="Accepted"))
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "Root docs")
    assert changelog.render(repo).startswith(f"# Changelog: {repo.name}\n")
    other = tmp_path_factory.mktemp("elsewhere") / "some-checkout"
    git(repo, "worktree", "add", "-q", str(other))
    assert changelog.render(other).startswith(f"# Changelog: {repo.name}\n")
    git(repo, "remote", "add", "origin", "https://github.com/opendap-project/blackbird.git")
    assert changelog.render(other).startswith("# Changelog: blackbird\n")
