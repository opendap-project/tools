"""odw security-check (pytest, in the root run's testpaths; the unittest suites beside it do not import odw): Debian version order, the archive index, and a run on built manifests, offline."""
import json
import lzma

import pytest

from odw import clikit, security_check as sc


@pytest.mark.parametrize("a, b, want", [
    ("1.0", "1.0", 0), ("1.0", "1.1", -1), ("1.10", "1.9", 1),
    ("1:0.1", "2.0", 1),                      # the epoch first
    ("1.0~rc1", "1.0", -1),                   # a tilde sorts before everything, even the end
    ("1.0-1", "1.0-2", -1), ("1.0-1+deb13u1", "1.0-1", 1),
    ("2.41-12", "2.41-12+deb13u1", -1), ("6.12.48-1", "6.12.48-1~bpo13+1", 1),
    ("1.0a", "1.0+", -1),                     # letters sort before non-letters
])
def test_debian_version_order(a, b, want):
    assert sc.vercmp(a, b) == want
    assert sc.vercmp(b, a) == -want


def test_an_index_keeps_each_package_s_newest_version():
    text = "Package: libc6\nVersion: 2.41-12\n\nPackage: libc6\nVersion: 2.41-12+deb13u1\n\nPackage: zlib1g\nVersion: 1:1.3\n"
    assert sc.parse_index(lzma.compress(text.encode())) == {"libc6": "2.41-12+deb13u1", "zlib1g": "1:1.3"}


def _blackbird(tmp_path, monkeypatch, packages):
    out = tmp_path / "blackbird/os/image/mkosi.output"
    out.mkdir(parents=True)
    (out.parent / "mkosi.conf").write_text("[Distribution]\nRelease=trixie\nMirror=https://mirror.test/debian/\n")
    (out / "qemu.manifest").write_text(json.dumps({"packages": [
        {"type": "deb", "name": n, "version": v} for n, v in packages.items()] + [{"type": "rpm", "name": "x"}]}))
    monkeypatch.setenv("ODAP_BLACKBIRD_DIR", str(tmp_path / "blackbird"))
    monkeypatch.setenv("ODAP_WORKSPACE_DIR", str(tmp_path))


def test_a_newer_security_version_fails_and_backports_count_only_when_pinned(tmp_path, monkeypatch, capsys):
    _blackbird(tmp_path, monkeypatch, {"libc6": "2.41-12", "curl": "8.14-1", "linux-image-arm64": "6.12-1"})
    archive = {"trixie-security": {"libc6": "2.41-12+deb13u1"}, "trixie-updates": {},
               "trixie-backports": {"curl": "8.15-1~bpo13+1", "linux-image-arm64": "6.16-1~bpo13+1"}}
    monkeypatch.setattr(sc, "index", lambda base, suite: archive[suite])
    assert sc.run(["--json", "--dry-run"]) == 1
    doc = json.loads(capsys.readouterr().out)
    assert [r["id"] for r in doc["results"]] == ["backports/linux-image-arm64", "security/libc6"]
    assert not (tmp_path / ".state").exists()  # --dry-run records nothing


def test_the_mirror_is_the_image_s_own(tmp_path, monkeypatch, capsys):
    _blackbird(tmp_path, monkeypatch, {"libc6": "2.41-12"})
    asked = []
    monkeypatch.setattr(sc, "index", lambda base, suite: asked.append((base, suite)) or {})
    assert sc.run(["--json", "--dry-run"]) == 0
    assert asked == [("https://security.debian.org/debian-security", "trixie-security"),
                     ("https://mirror.test/debian", "trixie-updates"), ("https://mirror.test/debian", "trixie-backports")]


def test_no_mirror_is_a_coded_error(tmp_path):
    (tmp_path / "image").mkdir()
    (tmp_path / "image/mkosi.conf").write_text("[Distribution]\nRelease=trixie\n")
    with pytest.raises(clikit.CliError) as e:
        sc.mirror(str(tmp_path))
    assert e.value.code == "mirror.not_found"


def test_up_to_date_passes_and_records_the_run(tmp_path, monkeypatch, capsys):
    _blackbird(tmp_path, monkeypatch, {"libc6": "2.41-12+deb13u1"})
    monkeypatch.setattr(sc, "index", lambda base, suite: {})
    assert sc.run(["--json"]) == 0
    assert json.loads(capsys.readouterr().out)["results"][0]["verdict"] == "pass"
    assert (tmp_path / ".state/security-check").read_text().splitlines()[1] == "0 updates"


def test_no_manifest_is_a_coded_error(tmp_path, monkeypatch):
    (tmp_path / "blackbird/os").mkdir(parents=True)
    monkeypatch.setenv("ODAP_BLACKBIRD_DIR", str(tmp_path / "blackbird"))
    with pytest.raises(clikit.CliError) as e:
        sc.run([])
    assert e.value.code == "manifest.not_found"


def test_blackbird_is_found_through_the_workspace_row(tmp_path, monkeypatch):
    (tmp_path / "public/blackbird/os").mkdir(parents=True)
    (tmp_path / "repos.tsv").write_text("path\trepository\npublic/blackbird\topendap-project/blackbird\n")
    monkeypatch.delenv("ODAP_BLACKBIRD_DIR", raising=False)
    monkeypatch.setenv("ODAP_WORKSPACE_DIR", str(tmp_path))
    assert sc.os_dir() == str(tmp_path / "public/blackbird/os")
    monkeypatch.setenv("ODAP_BLACKBIRD_OS_DIR", "/nowhere")  # the former variable is not read (HL-91)
    assert sc.os_dir() == str(tmp_path / "public/blackbird/os")


def test_the_record_never_follows_a_link(tmp_path):
    (tmp_path / "target").mkdir()
    (tmp_path / ".state").symlink_to(tmp_path / "target")
    with pytest.raises(clikit.CliError) as e:
        sc.record_run(str(tmp_path / ".state"), "x")
    assert e.value.code == "state.unsafe" and not (tmp_path / "target/security-check").exists()
    real = tmp_path / "real"
    real.mkdir()
    (real / "security-check").symlink_to(tmp_path / "victim")
    sc.record_run(str(real), "run\n")
    assert (real / "security-check").read_text() == "run\n" and not (real / "security-check").is_symlink()
    assert not (tmp_path / "victim").exists()


# --due: whether the periodic check is due, from the run record; offline, no blackbird checkout needed.

def _due(argv, capsys):
    code = sc.run(["--due", *argv])
    return code, capsys.readouterr()


def test_due_without_a_record_is_due_and_never_ran(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("ODAP_BLACKBIRD_DIR", raising=False)
    monkeypatch.setattr(sc, "index", lambda *a: pytest.fail("--due never downloads"))
    code, out = _due(["--record", str(tmp_path / "missing"), "--json"], capsys)
    doc = json.loads(out.out)
    assert code == 1 and doc["schema"] == "opendap.check-result/v1"
    (r,) = doc["results"]
    assert (r["id"], r["verdict"], r["value"]) == ("due", "fail", None)
    assert "never" in r["message"]


def test_due_follows_the_interval(tmp_path, monkeypatch, capsys):
    rec = tmp_path / "security-check"
    now = 1_800_000_000
    monkeypatch.setattr(sc.time, "time", lambda: now)
    rec.write_text(f"{now - 3 * 86400}\n0 updates\nqemu.manifest\n")
    code, out = _due(["--record", str(rec), "--json"], capsys)
    (r,) = json.loads(out.out)["results"]
    assert (code, r["verdict"], r["value"]) == (0, "pass", 3)
    code, out = _due(["--record", str(rec), "--interval-days", "2", "--json"], capsys)
    (r,) = json.loads(out.out)["results"]
    assert (code, r["verdict"], r["value"]) == (1, "fail", 3)
    assert "3 days ago" in r["message"]
    code, out = _due(["--record", str(rec)], capsys)
    assert code == 0 and out.out.startswith("Not due:")
    assert not (tmp_path / ".state").exists()  # --due records nothing


def test_due_defaults_to_the_record_a_run_writes(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ODAP_WORKSPACE_DIR", str(tmp_path))
    monkeypatch.setattr(sc.workspace, "root", lambda *a: tmp_path)
    (tmp_path / ".state").mkdir()
    (tmp_path / ".state/security-check").write_text(f"{int(sc.time.time())}\n")
    code, _ = _due(["--json"], capsys)
    assert code == 0


def test_due_with_an_unreadable_record_is_due(tmp_path, capsys):
    rec = tmp_path / "security-check"
    rec.write_text("not a time\n")
    code, out = _due(["--record", str(rec), "--json"], capsys)
    assert code == 1 and json.loads(out.out)["results"][0]["value"] is None


def test_due_never_reads_through_a_link(tmp_path, capsys):
    real = tmp_path / "real"
    real.write_text("1\n")
    (tmp_path / "link").symlink_to(real)
    with pytest.raises(clikit.CliError) as e:
        sc.run(["--due", "--record", str(tmp_path / "link")])
    assert (e.value.code, e.value.status) == ("record.unsafe", 2)


@pytest.mark.parametrize("argv", [["--due", "--interval-days", "0"], ["--due", "--interval-days", "x"],
                                  ["--interval-days", "3"], ["--record", "r"], ["--due", "--dry-run"]])
def test_due_options_are_checked(argv):
    # --record and --interval-days belong to --due; --due never records, so --dry-run with it is a usage error too.
    with pytest.raises(clikit.CliError) as e:
        sc.run(argv)
    assert (e.value.code, e.value.status) == ("input.invalid", 2)
