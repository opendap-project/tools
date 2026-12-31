"""The part record, opendap.part/v1: libs parts/manifest.toml, one [[file]] per external file of a part.

assign_ids(text, keys) gives every [[file]] without an id its id, <manufacturer key>/<MPN key>/<kind>, with -2, -3 ...
for further files of the same part and kind, in the order of the file, and adds `schema = "opendap.part/v1"` when it
is missing. It edits the text line by line: comments, order and every other value stay as written, and an id already
written is never changed. errors(doc, keys) is every schema error, every id used twice and, with the libs keys, every
id whose manufacturer part is not the manufacturer's library key.

The manufacturer key is the libs repository's (HL-13: one lower-case kebab key per manufacturer in every library,
directory and record, the display name a field). Keys.load(libs root) reads it from the library itself: the
generator data `kicad/generator/{parts,bga}/<key>/*.toml` maps each `[part] manufacturer` display name to its folder, and
every other library folder (lands, tails, footprints, symbols, 3D models) is a key without a display name, taken by
a manufacturer whose name derives to it once hyphens are ignored (C&K: c-k, library ck). Only a manufacturer with no
library is derived from its name.
"""
import pathlib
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


class Keys:
    """The libs repository's manufacturer keys: display name -> key, and the library keys with no display name."""

    def __init__(self, named=None, bare=()):
        self.named = dict(named or {})
        self.bare = set(bare) - set(self.named.values())

    @classmethod
    def load(cls, root):
        """The keys of the libs checkout at root, or None when root holds no kicad/generator."""
        lib = pathlib.Path(root) / "kicad"
        if not (lib / "generator").is_dir():
            return None
        named, clash = {}, []
        for sub in ("parts", "bga"):
            for path in sorted((lib / "generator" / sub).glob("*/*.toml")):
                data = tomllib.loads(path.read_text(encoding="utf-8"))
                part = data.get("part") if isinstance(data.get("part"), dict) else {}
                name = part.get("manufacturer", data.get("manufacturer"))
                if not isinstance(name, str):
                    continue
                if named.setdefault(name, path.parent.name) != path.parent.name:
                    clash.append(f"{name}: {named[name]} and {path.parent.name}")
        if clash:
            raise ValueError("one manufacturer under two library keys: " + "; ".join(clash))
        bare = {p.name for sub in ("parts", "bga", "lands", "tails") for p in (lib / "generator" / sub).glob("*/")}
        bare |= {p.name.split(".")[0] for d in ("footprints", "symbols", "3dmodels") for p in (lib / d).glob("*")}
        return cls(named, {k for k in bare if re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", k)})

    def key(self, name):
        if name in self.named:
            return self.named[name]
        derived = manufacturer_key(name)
        flat = [k for k in self.bare if k.replace("-", "") == derived.replace("-", "")]
        return flat[0] if len(flat) == 1 else derived


DERIVED = Keys()


def base_id(entry, keys=DERIVED):
    return f"{keys.key(entry['manufacturer'])}/{mpn_key(entry['mpn'])}/{entry['kind']}"


def _blocks(lines):
    """(start, end) line ranges of each [[file]] table, end exclusive; a table ends at the next table header."""
    starts = [i for i, line in enumerate(lines) if HEADER.match(line)]
    out = []
    for n, s in enumerate(starts):
        e = next((i for i in range(s + 1, len(lines)) if TABLE.match(lines[i])), len(lines))
        out.append((s, e))
    return out


def assign_ids(text, keys=DERIVED):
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
        base, n = base_id(entry, keys), 1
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


class MissingDependency(Exception):
    pass


def errors(doc, keys=None):
    """Every schema error of doc against opendap.part/v1, every id another entry already has and, with keys, every id
    whose manufacturer part is not the manufacturer's key."""
    try:
        from odw import schemas
    except ModuleNotFoundError as e:  # jsonschema: a dependency of the tools project, not of every host Python
        raise MissingDependency(e.name or str(e)) from e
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
        if keys is not None and isinstance(entry.get("manufacturer"), str):
            want = keys.key(entry["manufacturer"])
            if fid.split("/")[0] != want:
                out.append(f"file/{i}/id: '{fid}' starts with '{fid.split('/')[0]}', but the library key of "
                           f"'{entry['manufacturer']}' is '{want}' (ids are permanent: a new library takes the key the "
                           f"manifest already uses)")
    return out
