"""The workspace manifest (odw.manifest, HL-28): parsing with and without tomllib, validation, the lists a
workspace has and the repos.tsv a manifest generates."""
import pathlib
import subprocess
import sys

import pytest

from odw import manifest

CORE = pathlib.Path(__file__).resolve().parents[1]
FIXTURE = CORE.parent / "workspace" / "tests" / "fixtures" / "manifest" / "ws"
PUBLIC = (FIXTURE / "manifest.toml").read_text()


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def test_tomllib_and_the_subset_read_the_same_document():
    assert manifest.parse(PUBLIC) == manifest._subset(PUBLIC)
    doc = manifest.parse(PUBLIC)
    assert [r["path"] for r in manifest.repositories(doc)] == ["public/alpha", "public/beta"]
    assert manifest.overlay(doc) == {"path": "private/overlay", "repository": "example-org/overlay"}
    assert manifest.former(doc) == {"alpha-old": "public/alpha/old"}


def test_the_subset_refuses_what_it_does_not_read():
    with pytest.raises(manifest.ManifestError) as e:
        manifest._subset('schema = "x"\nlist = [1, 2]\n')
    assert e.value.line == 2
    with pytest.raises(manifest.ManifestError):
        manifest._subset('[overlay]\npath = "a"\n[overlay]\n')
    with pytest.raises(manifest.ManifestError):
        manifest._subset('[[repository]]\npath = "a"\npath = "b"\n')
    assert manifest._subset('a = "q\\"uote" # note\n') == {"a": 'q"uote'}


@pytest.mark.skipif(not pathlib.Path("/usr/bin/python3").exists(), reason="no system python3")
def test_it_loads_and_reads_on_the_system_python():
    """macOS's /usr/bin/python3 (3.9, no tomllib) is what a fresh machine runs bootstrap.sh with."""
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from odw import manifest; "
            "d = manifest.load(sys.argv[2]); print(sys.version_info[:2] >= (3, 9), len(manifest.repositories(d)))")
    r = subprocess.run(["/usr/bin/python3", "-I", "-c", code, str(CORE), str(FIXTURE / "manifest.toml")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == ["True", "2"]


def test_the_fixture_manifests_are_valid():
    assert manifest.problems(manifest.parse(PUBLIC), "public") == []
    assert manifest.problems(manifest.load(FIXTURE / "private/overlay/manifest.toml"), "overlay") == []


@pytest.mark.parametrize("text, kind, found", [
    ('schema = "opendap.workspace-manifest/v2"\n', "public", "schema: must be"),
    ('schema = "opendap.workspace-manifest/v1"\n[[repository]]\npath = "private/x"\nrepository = "o/x"\n'
     'visibility = "private"\n', "public", "visibility: private in a public manifest"),
    ('schema = "opendap.workspace-manifest/v1"\n[[repository]]\npath = "public/x"\nrepository = "o/x"\n'
     'visibility = "public"\n', "overlay", "is not under private/"),
    ('schema = "opendap.workspace-manifest/v1"\n[[repository]]\npath = "public/../x"\nrepository = "o/x"\n'
     'visibility = "public"\n', "public", "inside the workspace"),
    ('schema = "opendap.workspace-manifest/v1"\n[[repository]]\npath = "public/a"\nrepository = "o/x"\n'
     'visibility = "public"\n[[repository]]\npath = "public/b"\nrepository = "p/x"\nvisibility = "public"\n',
     "public", "x already listed"),
    ('schema = "opendap.workspace-manifest/v1"\n[[repository]]\npath = "public/a"\nrepository = "o/a"\n'
     'visibility = "public"\nbranch = "main"\n', "public", "branch: unknown key"),
    ('schema = "opendap.workspace-manifest/v1"\n[overlay]\npath = "private/a/b"\nrepository = "o/a"\n',
     "public", "overlay.path"),
    ('schema = "opendap.workspace-manifest/v1"\n[overlay]\npath = "private/a"\nrepository = "o/a"\n',
     "overlay", "only the public manifest names"),
    ('schema = "opendap.workspace-manifest/v1"\n[[former]]\nname = "Old"\npath = "public/a"\n', "public",
     "former[0].name"),
])
def test_problems(text, kind, found):
    bad = manifest.problems(manifest.parse(text), kind)
    assert any(found in p for p in bad), bad


def test_only_a_workspace_manifest_makes_a_list(tmp_path):
    write(tmp_path / "public/libs/manifest.toml", 'schema = "opendap.part/v1"\n')
    assert not manifest.is_workspace_manifest(tmp_path / "public/libs/manifest.toml")
    assert not manifest.is_workspace_manifest(write(tmp_path / "broken.toml", "schema = [\n"))
    assert manifest.lists(tmp_path) == []
    write(tmp_path / "repos.tsv", "path\trepository\npublic/a\to/a\n")
    assert manifest.lists(tmp_path) == [(tmp_path / "repos.tsv", "public")]
    write(tmp_path / "manifest.toml", PUBLIC)
    write(tmp_path / "private/overlay/repos.tsv", "path\trepository\nprivate/n\to/n\n")
    assert manifest.lists(tmp_path) == [(tmp_path / "manifest.toml", "public"),
                                        (tmp_path / "private/overlay/repos.tsv", "overlay")]
    write(tmp_path / "private/overlay/manifest.toml", (FIXTURE / "private/overlay/manifest.toml").read_text())
    assert manifest.lists(tmp_path)[1] == (tmp_path / "private/overlay/manifest.toml", "overlay")
    rows = manifest.entries(tmp_path / "private/overlay/manifest.toml", "overlay")
    assert {r["visibility"] for r in rows} == {"private"}
    assert manifest.entries(tmp_path / "private/overlay/repos.tsv", "overlay")[0]["visibility"] == "private"


def test_the_legacy_list_it_generates():
    assert manifest.legacy_tsv(manifest.parse(PUBLIC)) == (FIXTURE / "repos.tsv").read_text()


def test_rows_that_leave_the_workspace_are_never_returned():
    doc = manifest.parse('schema = "opendap.workspace-manifest/v1"\n[[repository]]\npath = "/etc"\n'
                         'repository = "o/e"\nvisibility = "public"\n[[former]]\nname = "x"\npath = "../x"\n')
    assert manifest.repositories(doc) == [] and manifest.former(doc) == {}


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))


def test_a_repos_tsv_row_that_leaves_the_workspace_or_breaks_a_line_is_dropped(tmp_path):
    f = write(tmp_path / "repos.tsv", "path\trepository\n../up\to/up\npublic/a\to/a\npublic/b\tnot a slug\n")
    assert [r["path"] for r in manifest.read_legacy(f)] == ["public/a"]


def test_a_git_folder_is_never_a_row():
    for path in ("public/a/.git", "public/.Git/hooks"):
        doc = manifest.parse(f'schema = "opendap.workspace-manifest/v1"\n[[repository]]\npath = "{path}"\n'
                             'repository = "o/a"\nvisibility = "public"\n')
        assert manifest.repositories(doc) == []
        assert any(".git" in p for p in manifest.problems(doc))
