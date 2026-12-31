"""odw docs adr: an ADR folder's front matter against opendap.adr-front-matter/v1, and what a schema cannot see.

The front matter is the header (`- **Key:** value` items after the title, docs gates §Header), read with its keys in
lower case. An accepted ADR keeps its decision text: what changes later goes into the front matter, never into the
body. Rules:

- adr-name: the file is `NNNN-slug.md` and its title `# ADR NNNN: ...` with the same number;
- adr-header: the front matter passes the schema (Status a bare state, every key known, notes dated);
- adr-amendment-in-body: an `## Amendment` section in the body;
- adr-reciprocal: within one folder, `Supersedes` and `Superseded by` (the Status) name each other, and so do
  `Amends` and `Amended by`.
"""
import pathlib
import re

from odw import schemas
from odw.docs import Finding, header

SCHEMA = "adr-front-matter"
FILE = re.compile(r"^(\d{4})-[a-z0-9-]+\.md$")
TITLE = re.compile(r"^# ADR (\d{4}):\s+\S")
# A link to an ADR of the same folder: no folder in the target.
LOCAL = re.compile(r"\[(?:[a-z0-9-]+ )?ADR (\d{4})\]\((\d{4})-[^)/\s]*\.md\)")
AMENDMENT = re.compile(r"^##+ Amendment\b", re.M)


def _locals(value):
    """The numbers of the same-folder ADRs a front-matter value links."""
    return {m.group(2) for m in LOCAL.finditer(value or "")}


def _one(path):
    """(number, front matter, findings) of one ADR file."""
    text = path.read_text(errors="replace")
    rel, out = str(path), []
    fm = FILE.match(path.name)
    first = next((line for line in text.splitlines() if line.strip()), "")
    tm = TITLE.match(first)
    if not fm or not tm or fm.group(1) != tm.group(1):
        out.append(Finding(rel, 1, "adr-name", "error",
                           f"file {path.name} and title {first[:40]!r} do not carry the same ADR number"))
    front = header(text)
    for e in schemas.errors(front, SCHEMA):
        out.append(Finding(rel, 1, "adr-header", "error", e))
    m = AMENDMENT.search(text)
    if m:
        line = text[:m.start()].count("\n") + 1
        out.append(Finding(rel, line, "adr-amendment-in-body", "error",
                           "an amendment goes into the front matter (Amended by, Notes), never into the decision text"))
    return (fm.group(1) if fm else None), front, out


def check_folder(folder):
    """Every finding of the ADRs in one folder (`NNNN-*.md`; README and other files are skipped)."""
    folder = pathlib.Path(folder)
    adrs, out = {}, []
    for path in sorted(folder.glob("[0-9][0-9][0-9][0-9]-*.md")):
        number, front, found = _one(path)
        out += found
        if number:
            adrs[number] = (path, front)
    pairs = (("supersedes", "status", "Superseded by"), ("amends", "amended by", "Amended by"))
    for number, (path, front) in adrs.items():
        for forward, backward, label in pairs:
            for other in sorted(_locals(front.get(forward))):
                if other in adrs and number not in _locals(adrs[other][1].get(backward)):
                    out.append(Finding(str(adrs[other][0]), 1, "adr-reciprocal", "error",
                                       f"ADR {number} {forward} it: its front matter names ADR {number} in {label}"))
            for other in sorted(_locals(front.get(backward))):
                if backward == "status" and not front.get("status", "").startswith("Superseded by"):
                    continue
                if other in adrs and number not in _locals(adrs[other][1].get(forward)):
                    out.append(Finding(str(adrs[other][0]), 1, "adr-reciprocal", "error",
                                       f"ADR {number} names it in {label}: its front matter names ADR {number} in "
                                       f"{forward.capitalize()}"))
    return out
