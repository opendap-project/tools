"""The part record, opendap.part/v1: libs parts/manifest.toml, one [[file]] per external file of a part.

assign_ids(text, keys) gives every [[file]] without an id its id, <manufacturer key>/<MPN key>/<kind>, with -2, -3 ...
for a further file whose key is already taken (the same part and kind, or another MPN that folds to the same key), in
the order of the file, and adds `schema = "opendap.part/v1"` when it is missing. It edits the text line by line:
comments, order and every other value stay as written, and an id already written is never changed. errors(doc) is
every schema error and every id used twice: the check never recomputes an id, so a manufacturer renamed later moves
nothing. rekey(text, keys) recomputes every id once, for a manifest whose ids nothing outside libs cites yet
(citations(ids, roots) finds the ones that are).

The manufacturer key is the libs repository's (HL-13: one lower-case kebab key per manufacturer in every library,
directory and record, the display name a field). Keys.load(libs root) reads it from the library itself: the
generator data `kicad/generator/{parts,bga}/<key>/*.toml` maps each `[part] manufacturer` display name to its folder, and
every other library folder (lands, tails, footprints, symbols, 3D models) is a key without a display name, taken by
a manufacturer whose name derives to it once hyphens are ignored (C&K: c-k, library ck). Only a manufacturer with no
library is derived from its name.
"""
import os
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
    """The MPN in lower case, ASCII only, each run of characters outside a-z 0-9 one hyphen (the `mpn` field keeps the
    MPN as printed)."""
    key = manufacturer_key(mpn)
    if not key:
        raise ValueError(f"MPN {mpn!r} has no letter or digit to key on")
    return key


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


def _parse(text):
    entries = tomllib.loads(text).get("file", [])
    lines = text.splitlines(keepends=True)
    blocks = _blocks(lines)
    if len(blocks) != len(entries):
        raise ValueError(f"{len(entries)} [[file]] entries but {len(blocks)} '[[file]]' header lines")
    return entries, lines, blocks


def _free(entry, keys, used):
    base, n = base_id(entry, keys), 1
    new = base
    while new in used:
        n += 1
        new = f"{base}-{n}"
    used.add(new)
    return new


ID_LINE = re.compile(r'^id\s*=\s*"[^"]*"\s*(#.*)?\n?$')


def rekey(text, keys=DERIVED):
    """(text with every id recomputed in manifest order, [(old id, new id)] for each id that changes). Only the id
    lines change."""
    entries, lines, blocks = _parse(text)
    used, moved = set(), []
    for (start, end), entry in zip(blocks, entries):
        new = _free(entry, keys, used)
        if entry.get("id") == new:
            continue
        at = [i for i in range(start + 1, end) if ID_LINE.match(lines[i])]
        if len(at) != 1:
            raise ValueError(f"[[file]] at line {start + 1}: {len(at)} 'id = ...' lines, rekey edits exactly one")
        lines[at[0]] = f'id = "{new}"\n'
        moved.append((entry["id"], new))
    return "".join(lines), moved


def citations(ids, roots):
    """[(path, id)] for every file tracked in a git repository under `roots` that names one of `ids`."""
    import subprocess
    import tempfile
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}  # never a hook's repository (HL-64)
    ids = sorted(set(ids))
    out = []
    if not ids:
        return out
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as fh:
        fh.write("\n".join(ids) + "\n")
    try:
        for root in roots:
            p = subprocess.run(["git", "-C", str(root), "grep", "-I", "-l", "-F", "-f", fh.name], capture_output=True,
                               text=True, env=env, stdin=subprocess.DEVNULL, check=False)
            if p.returncode not in (0, 1):
                raise ValueError(f"{root}: git grep failed: {p.stderr.strip()}")
            for rel in p.stdout.splitlines():
                path = pathlib.Path(root) / rel
                body = path.read_text(encoding="utf-8", errors="replace")
                out += [(str(path), i) for i in ids if re.search(r"(?<![\w./-])" + re.escape(i) + r"(?![\w.-])",
                                                                   body)]
    finally:
        pathlib.Path(fh.name).unlink()
    return out


def assign_ids(text, keys=DERIVED):
    entries, lines, blocks = _parse(text)
    used = {e["id"] for e in entries if "id" in e}
    inserts = {}
    for (start, _), entry in zip(blocks, entries):
        if "id" not in entry:
            inserts[start] = f'id = "{_free(entry, keys, used)}"\n'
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


def errors(doc):
    """Every schema error of doc against opendap.part/v1 and every id another entry already has. Format, uniqueness
    and presence only: an id is never recomputed here."""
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
    return out
