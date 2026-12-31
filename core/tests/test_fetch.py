"""core/odw/fetch.py (HL-12): the one hash-verified fetch cache. Downloads go to a .part file and are installed only
when they verify; a cached file is verified before it is reused; --check never downloads. Offline: file:// URLs."""
import hashlib
import json
import os
import pathlib
import subprocess
import sys

import pytest

CORE = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE))
from odw import fetch  # noqa: E402

PDF = b"%PDF-1.7 fake datasheet\n"
DIGEST = hashlib.sha256(PDF).hexdigest()


@pytest.fixture
def src(tmp_path):
    p = tmp_path / "src" / "x1.pdf"
    p.parent.mkdir()
    p.write_bytes(PDF)
    return p


def test_downloads_verifies_and_installs(tmp_path, src):
    dest = tmp_path / "cache" / "x1.pdf"
    r = fetch.fetch(src.as_uri(), dest, sha256=DIGEST)
    assert (r["status"], r["sha256"]) == ("downloaded", DIGEST)
    assert dest.read_bytes() == PDF and not dest.with_name("x1.pdf.part").exists()


def test_a_verified_cached_file_is_reused(tmp_path, src):
    dest = tmp_path / "x1.pdf"
    dest.write_bytes(PDF)
    src.unlink()  # a fetch would fail
    assert fetch.fetch(src.as_uri(), dest, sha256=DIGEST)["status"] == "cached"


def test_a_mismatching_download_is_never_installed(tmp_path, src):
    dest = tmp_path / "x1.pdf"
    r = fetch.fetch(src.as_uri(), dest, sha256="0" * 64)
    assert r["status"] == "hash-mismatch" and r["sha256"] == DIGEST
    assert not dest.exists() and not dest.with_name("x1.pdf.part").exists()


def test_a_stale_cached_file_is_fetched_again(tmp_path, src):
    dest = tmp_path / "x1.pdf"
    dest.write_bytes(b"old revision")
    assert fetch.fetch(src.as_uri(), dest, sha256=DIGEST)["status"] == "downloaded"
    assert dest.read_bytes() == PDF


def test_check_never_downloads(tmp_path, src):
    dest = tmp_path / "cache" / "x1.pdf"
    assert fetch.fetch(src.as_uri(), dest, sha256=DIGEST, check=True)["status"] == "missing"
    assert not (tmp_path / "cache").exists()
    dest.parent.mkdir()
    dest.write_bytes(b"old revision")
    assert fetch.fetch(src.as_uri(), dest, sha256=DIGEST, check=True)["status"] == "hash-mismatch"
    assert dest.read_bytes() == b"old revision"


def test_without_a_hash_it_reports_the_digest_to_record(tmp_path, src):
    r = fetch.fetch(src.as_uri(), tmp_path / "x1.pdf")
    assert (r["status"], r["sha256"]) == ("downloaded", DIGEST)


def test_a_rejected_download_is_removed(tmp_path, src):
    dest = tmp_path / "x1.pdf"
    r = fetch.fetch(src.as_uri(), dest, validate=lambda data: "not a zip" if not data.startswith(b"PK") else None)
    assert r == {"status": "error", "path": str(dest), "error": "not a zip"}
    assert not dest.exists() and not dest.with_name("x1.pdf.part").exists()


def test_a_failed_download_is_an_error(tmp_path):
    r = fetch.fetch((tmp_path / "nowhere.pdf").as_uri(), tmp_path / "x1.pdf")
    assert r["status"] == "error" and r["error"]


def test_a_link_at_dest_is_refused(tmp_path, src):
    dest = tmp_path / "x1.pdf"
    os.symlink(tmp_path / "elsewhere", dest)
    assert fetch.fetch(src.as_uri(), dest, sha256=DIGEST)["status"] == "error"
    assert not (tmp_path / "elsewhere").exists()


def test_cache_paths(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    assert fetch.cache_root("parts") == tmp_path / "opendap" / "parts"
    assert fetch.part_path("texas-instruments", "TPS62136/A", "a b.zip") == (
        tmp_path / "opendap" / "parts" / "texas-instruments" / "TPS62136-A" / "a b.zip")
    monkeypatch.delenv("XDG_CACHE_HOME")
    assert fetch.cache_root("qemu.noindex") == pathlib.Path.home() / ".cache" / "opendap" / "qemu.noindex"


def run(*argv):
    return subprocess.run([sys.executable, str(CORE / "odw" / "fetch.py"), *argv], capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=60)


def test_cli_fetches_and_prints_json(tmp_path, src):
    dest = tmp_path / "x1.pdf"
    r = run(src.as_uri(), "--out", str(dest), "--sha256", DIGEST, "--json")
    assert r.returncode == 0, r.stderr
    doc = json.loads(r.stdout)
    assert doc["schema"] == "opendap.fetch/v1" and doc["status"] == "downloaded"


def test_cli_mismatch_exits_1_with_a_code(tmp_path, src):
    r = run(src.as_uri(), "--out", str(tmp_path / "x1.pdf"), "--sha256", "0" * 64)
    assert r.returncode == 1 and "download.checksum" in r.stderr


def test_cli_dry_run_writes_nothing(tmp_path, src):
    r = run(src.as_uri(), "--out", str(tmp_path / "d" / "x1.pdf"), "--sha256", DIGEST, "--dry-run")
    assert r.returncode == 0 and "would fetch" in r.stderr and not (tmp_path / "d").exists()


def test_cli_usage(tmp_path):
    assert run("--help").returncode == 0
    assert run("--odw-no-such-flag").returncode == 2


@pytest.mark.parametrize("manufacturer,mpn,filename", [
    ("acme", "..", "x.pdf"), ("..", "X1", "x.pdf"), ("acme", "", "x.pdf"), ("acme", "X1", "../x.pdf"),
    ("acme", "X1", ".."), ("acme", "X1", ""), ("acme", "X1", "a/b.pdf"), ("acme", "...", "x.pdf"),
    ("Acme", "X1", "x.pdf"), ("acme inc", "X1", "x.pdf"), ("acme-", "X1", "x.pdf"),
])
def test_part_path_stays_inside_the_cache(monkeypatch, tmp_path, manufacturer, mpn, filename):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    with pytest.raises(ValueError):
        fetch.part_path(manufacturer, mpn, filename)


def test_maker_key_is_the_derived_library_key():
    assert fetch.maker_key("Texas Instruments") == "texas-instruments"
    assert fetch.maker_key("Würth Elektronik eiSos") == "wurth-elektronik-eisos"
    assert fetch.maker_key("Diodes Inc.") == "diodes-inc"


def test_part_path_adopts_the_display_name_folder(monkeypatch, tmp_path):
    """A cache filled before HL-60 named the maker folder after the display name: the first use renames it."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    old = tmp_path / "opendap" / "parts" / "Texas-Instruments" / "TPS62136"
    old.mkdir(parents=True)
    (old / "ds.pdf").write_bytes(b"%PDF-1")
    path = fetch.part_path("texas-instruments", "TPS62136", "ds.pdf", legacy="Texas Instruments")
    assert path.read_bytes() == b"%PDF-1"
    assert sorted(p.name for p in (tmp_path / "opendap" / "parts").iterdir()) == ["texas-instruments"]


def test_part_path_merges_a_display_name_folder_into_the_key_folder(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    root = tmp_path / "opendap" / "parts"
    (root / "ECS" / "A1").mkdir(parents=True)
    (root / "ECS" / "A1" / "a.pdf").write_bytes(b"old-a")
    (root / "ECS" / "B2").mkdir()
    (root / "ECS" / "B2" / "b.pdf").write_bytes(b"old-b")
    (root / "ecs-inc" / "A1").mkdir(parents=True)
    (root / "ecs-inc" / "A1" / "a.pdf").write_bytes(b"new-a")
    if {p.name for p in root.iterdir()} != {"ECS", "ecs-inc"}:
        pytest.skip("case-insensitive file system folds the two folders")
    fetch.part_path("ecs-inc", "A1", "a.pdf", legacy="ECS")
    assert (root / "ecs-inc" / "A1" / "a.pdf").read_bytes() == b"new-a"   # the key folder's file wins
    assert (root / "ecs-inc" / "B2" / "b.pdf").read_bytes() == b"old-b"   # the rest moves over
    assert not (root / "ECS" / "B2").exists()


def test_part_path_case_only_rename(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    root = tmp_path / "opendap" / "parts"
    (root / "Murata" / "X").mkdir(parents=True)
    (root / "Murata" / "X" / "f.pdf").write_bytes(b"m")
    assert fetch.part_path("murata", "X", "f.pdf", legacy="Murata").read_bytes() == b"m"
    assert [p.name for p in root.iterdir()] == ["murata"]


def test_part_path_without_a_legacy_folder_touches_nothing(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    path = fetch.part_path("murata", "X", "f.pdf", legacy="Murata")
    assert path == tmp_path / "opendap" / "parts" / "murata" / "X" / "f.pdf"
    assert not (tmp_path / "opendap").exists()
