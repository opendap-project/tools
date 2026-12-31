"""The part record, opendap.part/v1: libs parts/manifest.toml, one [[file]] per external file of a part.

assign_ids(text) gives every [[file]] without an id its id, <manufacturer key>/<MPN key>/<kind>, with -2, -3 ... for
further files of the same part and kind, in the order of the file, and adds `schema = "opendap.part/v1"` when it is
missing. It edits the text line by line: comments, order and every other value stay as written, and an id already
written is never changed. errors(doc) is every schema error plus every id used twice.
"""
import re
import tomllib
import unicodedata

SCHEMA = "opendap.part/v1"
HEADER = re.compile(r"^\[\[file\]\]\s*(#.*)?$")
TABLE = re.compile(r"^\s*\[")


def manufacturer_key(name):
    """The manufacturer's name in lower-case kebab case, ASCII only."""
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")


def mpn_key(mpn):
    """The MPN with every character outside A-Z a-z 0-9 . _ - replaced by a hyphen (the file name rule)."""
    return re.sub(r"[^A-Za-z0-9._-]", "-", mpn)


def base_id(entry):
    return f"{manufacturer_key(entry['manufacturer'])}/{mpn_key(entry['mpn'])}/{entry['kind']}"


def _blocks(lines):
    """(start, end) line ranges of each [[file]] table, end exclusive; a table ends at the next table header."""
    starts = [i for i, line in enumerate(lines) if HEADER.match(line)]
    out = []
    for n, s in enumerate(starts):
        e = next((i for i in range(s + 1, len(lines)) if TABLE.match(lines[i])), len(lines))
        out.append((s, e))
    return out


def assign_ids(text):
    entries = tomllib.loads(text).get("file", [])
    lines = text.splitlines(keepends=True)
    blocks = _blocks(lines)
    if len(blocks) != len(entries):
        raise ValueError(f"{len(entries)} [[file]] entries but {len(blocks)} '[[file]]' header lines")
    used = {e["id"] for e in entries if "id" in e}
    inserts = {}
    for (start, _), entry in zip(blocks, entries):
        if "id" in entry:
            continue
        base, n = base_id(entry), 1
        new = base
        while new in used:
            n += 1
            new = f"{base}-{n}"
        used.add(new)
        inserts[start] = f'id = "{new}"\n'
    out = []
    for i, line in enumerate(lines):
        out.append(line)
        if i in inserts:
            out.append(inserts[i])
    result = "".join(out)
    if "schema" not in tomllib.loads(text):
        first = blocks[0][0] if blocks else len(lines)
        head = "".join(lines[:first]) if blocks else result
        rest = result[len(head):]
        result = head.rstrip("\n") + ("\n\n" if head.strip() else "") + f'schema = "{SCHEMA}"\n\n' + rest
    return result


def errors(doc):
    """Every schema error of doc against opendap.part/v1, then every id another entry already has."""
    from odw import schemas
    out = schemas.errors(doc, "part")
    seen = {}
    for i, entry in enumerate(doc.get("file", []) if isinstance(doc.get("file"), list) else []):
        fid = entry.get("id") if isinstance(entry, dict) else None
        if not isinstance(fid, str):
            continue
        if fid in seen:
            out.append(f"file/{i}/id: '{fid}' is also file/{seen[fid]}'s id")
        else:
            seen[fid] = i
    return out
