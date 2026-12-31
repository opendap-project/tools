"""The shared hooks' manifest (.pre-commit-hooks.yaml at this root): the ids and arguments other repositories pin stay
as they were, every entry is an executable of this checkout, and the hooks' README lists every hook."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
MANIFEST = ROOT / ".pre-commit-hooks.yaml"
README = ROOT / "workspace" / "hooks" / "README.md"


def hooks():
    text = MANIFEST.read_text()
    return [dict(re.findall(r"^\s+(\w+): (.*)$", "  id: " + block, re.M)) for block in text.split("- id: ")[1:]]


def test_ids_entries_and_files():
    got = {h["id"]: (h["entry"], h.get("files")) for h in hooks()}
    check = "electronics/hooks/kicad-check.py"
    assert got["kicad-erc"] == (f"{check} erc", r"\.kicad_sch$")
    assert got["kicad-drc"] == (f"{check} drc", r"\.kicad_pcb$")
    assert got["no-stray-files"] == ("workspace/hooks/no-stray-files.sh", r"\.(pdf|html?)$")
    assert got["kicad-dru-composed"][0] == "electronics/pcb/dru/compose.py check"
    # Rule-set test boards as data, without KiCad, only when a rule set changes (HL-20).
    assert got["dru-testboards"] == ("electronics/pcb/dru/boards.py board --check",
                                     r"^kicad/design-rules/.*\.(kicad_dru|toml|json)$")
    # The craft standard's tables against this release's rules (HL-43); the library generators read the rules
    # themselves since HL-137, so no copy of the limits is checked.
    assert got["craft-rules-current"][0] == "electronics/bin/odw-craft rules render --check"
    # The library generators at a consumer's pinned release, on the data its args name (HL-19).
    for g in ("kigen", "bga", "generic", "fpctail"):
        assert got[f"{g}-current"][0] == f"electronics/bin/odw-library {g} --check"
    # The part record, libs parts/manifest.toml, against opendap.part/v1 (HL-14).
    # ADR front matter on the folders of changed ADRs (T1-07).
    assert got["adr-front-matter"] == ("workspace/hooks/adr-front-matter.sh", r"(^|/)docs/adr/[0-9]{4}-[^/]*\.md$")
    assert got["part-record"] == ("parts/hooks/part-record.sh", r"^parts/manifest\.toml$")
    # Interface records, their profiles and data against opendap.interface/v1 (HL-47).
    assert got["interface-records"] == ("core/hooks/interface-records.sh", r"(^|/)interfaces/[^/]+/")
    # The Python KiCad's bundled interpreter runs, from the changed .py files (P-19 follow-up).
    assert got["kicad-python-compat"] == ("electronics/hooks/kicad-python-compat.py", r"\.py$")
    assert set(got) == {"kicad-erc", "kicad-drc", "kicad-python-compat", "no-fab-outputs", "no-stray-files", "kicad-dru-composed",
                        "outputs-current", "outputs-regenerate", "crate-folders", "docs-check", "adr-front-matter", "requirement-ids",
                        "craft-rules-current",
                        "kigen-current", "bga-current", "generic-current", "fpctail-current", "dru-testboards",
                        "part-record", "interface-records"}


def test_every_entry_is_an_executable_here():
    for h in hooks():
        entry = ROOT / h["entry"].split()[0]
        assert entry.is_file() and entry.stat().st_mode & 0o111, h["id"]


def test_readme_lists_every_hook():
    table = set(re.findall(r"^\| `([a-z-]+)` \|", README.read_text(), re.M))
    assert table == {h["id"] for h in hooks()}
