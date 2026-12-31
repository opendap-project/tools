"""The workspace manifest (`manifest.toml`, opendap.workspace-manifest/v1): which repositories form the workspace.

The public manifest sits at the workspace root and lists the public repositories (`[[repository]]`: path, GitHub
repository, visibility), the private overlay it points to (`[overlay]`) and the repositories RFC 0017 merged into
a root (`[[former]]`: former name and the folder that holds its content now). The private overlay keeps a manifest
of its own, private/<overlay>/manifest.toml, with the same schema and its private repositories only.

Until every reader has moved, each manifest has a generated `repos.tsv` beside it (`legacy_tsv`), the list the
tools read before HL-28: readers take the manifest when there is one and that list otherwise.

Loads on Python 3.9 (macOS's own python3, which a fresh machine runs `scripts/bootstrap.sh` with, and KiCad's): with
no tomllib, the manifest is read as the TOML subset it is written in (comments, `key = "string"`, `[table]`,
`[[array]]`). Spec: workspace/docs/specs/workspace-manifest.md.
"""
import pathlib
import re

SCHEMA = "opendap.workspace-manifest/v1"
NAME = "manifest.toml"
LEGACY = "repos.tsv"
VISIBILITY = ("public", "private")
_PATH = re.compile(r"[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*")
_REPOSITORY = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+")
_FORMER = re.compile(r"[a-z0-9][a-z0-9._-]*")
_KEYS = {"repository": {"path", "repository", "visibility"}, "overlay": {"path", "repository"},
         "former": {"name", "path"}}
_LINE = re.compile(r'([A-Za-z0-9_-]+)\s*=\s*"((?:[^"\\]|\\["\\])*)"\s*(#.*)?')


class ManifestError(Exception):
    """A manifest that does not parse: `message`, and the 1-based `line` when known."""

    def __init__(self, message, line=None):
        super().__init__(message)
        self.message, self.line = message, line


def _subset(text):
    """The manifest's TOML subset, without tomllib: comments, `key = "basic string"`, `[table]`, `[[array]]`."""
    doc, table = {}, None
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = re.fullmatch(r"\[\[\s*([a-z]+)\s*\]\]\s*(#.*)?", line)
        if m:
            if not isinstance(doc.setdefault(m[1], []), list):
                raise ManifestError(f"{m[1]} is both a table and an array of tables", n)
            table = {}
            doc[m[1]].append(table)
            continue
        m = re.fullmatch(r"\[\s*([a-z]+)\s*\]\s*(#.*)?", line)
        if m:
            if m[1] in doc:
                raise ManifestError(f"table {m[1]} defined twice", n)
            table = doc[m[1]] = {}
            continue
        m = _LINE.fullmatch(line)
        if not m:
            raise ManifestError("not in the manifest's TOML subset (key = \"string\", [table], [[array]])", n)
        target = doc if table is None else table
        if m[1] in target:
            raise ManifestError(f"key {m[1]} defined twice", n)
        target[m[1]] = m[2].replace('\\"', '"').replace("\\\\", "\\")
    return doc


def parse(text):
    """The manifest document as Python data; ManifestError when it is not valid TOML."""
    try:
        import tomllib
    except ImportError:  # Python 3.9 / 3.10
        return _subset(text)
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        m = re.search(r"at line (\d+)", str(e))
        raise ManifestError(str(e), int(m[1]) if m else None) from None


def load(path):
    """The manifest at `path`; ManifestError when it does not parse, OSError when it cannot be read."""
    return parse(pathlib.Path(path).read_text(encoding="utf-8"))


def is_workspace_manifest(path):
    """True when `path` is a file whose `schema` is opendap.workspace-manifest/v1. Other files called manifest.toml
    (a devkit release, libs' part record) never make a folder a workspace."""
    path = pathlib.Path(path)
    if not path.is_file():
        return False
    try:
        return load(path).get("schema") == SCHEMA
    except (ManifestError, OSError, UnicodeDecodeError):
        return False


def _inside(path):
    """A relative folder inside the workspace: no `.` or `..` component, and none called `.git` (any case), so a
    row never names a repository's own git folder."""
    return isinstance(path, str) and bool(_PATH.fullmatch(path)) and not any(
        p in (".", "..") or p.lower() == ".git" for p in path.split("/"))


def problems(doc, kind="public"):
    """Every problem of a parsed manifest, as strings (empty when it is valid). `kind` is `public` for the
    workspace root's manifest and `overlay` for a private overlay's: the public one lists public repositories under
    public/ only and may name the overlay; an overlay lists private repositories under private/ only."""
    out = []
    if doc.get("schema") != SCHEMA:
        out.append(f"schema: must be {SCHEMA}")
    for key in sorted(set(doc) - {"schema", *_KEYS}):
        out.append(f"{key}: unknown key")
    want = "public" if kind == "public" else "private"
    seen_path, seen_name = {}, {}
    for i, r in enumerate(_tables(doc, "repository", out)):
        where = f"repository[{i}]"
        out += [f"{where}.{k}: unknown key" for k in sorted(set(r) - _KEYS["repository"])]
        path, repo, vis = r.get("path"), r.get("repository"), r.get("visibility")
        if not _inside(path):
            out.append(f"{where}.path: a relative folder inside the workspace (no '..', no '.git', no leading '/')")
        elif not path.startswith(want + "/"):
            out.append(f"{where}.path: {path} is not under {want}/ (a {kind} manifest)")
        if not (isinstance(repo, str) and _REPOSITORY.fullmatch(repo)):
            out.append(f"{where}.repository: owner/name, as on GitHub")
        if vis not in VISIBILITY:
            out.append(f"{where}.visibility: one of {', '.join(VISIBILITY)}")
        elif vis != want:
            out.append(f"{where}.visibility: {vis} in a {kind} manifest (only {want} repositories)")
        for seen, value, what in ((seen_path, path, "path"), (seen_name, _name(repo), "repository name")):
            if isinstance(value, str) and value in seen:
                out.append(f"{where}.{what.split()[0]}: {value} already listed as repository[{seen[value]}]")
            elif isinstance(value, str):
                seen[value] = i
    if "overlay" in doc:
        o = doc["overlay"]
        if kind != "public":
            out.append("overlay: only the public manifest names the private overlay")
        elif not isinstance(o, dict):
            out.append("overlay: a table")
        else:
            out += [f"overlay.{k}: unknown key" for k in sorted(set(o) - _KEYS["overlay"])]
            if not (_inside(o.get("path")) and o["path"].startswith("private/") and o["path"].count("/") == 1):
                out.append("overlay.path: private/<name>")
            if not (isinstance(o.get("repository"), str) and _REPOSITORY.fullmatch(o["repository"])):
                out.append("overlay.repository: owner/name, as on GitHub")
    names = set()
    for i, f in enumerate(_tables(doc, "former", out)):
        where = f"former[{i}]"
        out += [f"{where}.{k}: unknown key" for k in sorted(set(f) - _KEYS["former"])]
        if not (isinstance(f.get("name"), str) and _FORMER.fullmatch(f["name"])):
            out.append(f"{where}.name: a repository name (lower case)")
        elif f["name"] in names:
            out.append(f"{where}.name: {f['name']} listed twice")
        else:
            names.add(f["name"])
        if not _inside(f.get("path")):
            out.append(f"{where}.path: a relative folder inside the workspace")
    return out


def _tables(doc, key, out):
    v = doc.get(key, [])
    if not isinstance(v, list) or not all(isinstance(t, dict) for t in v):
        out.append(f"{key}: an array of tables ([[{key}]])")
        return []
    return v


def _name(repo):
    return repo.rsplit("/", 1)[-1] if isinstance(repo, str) else None


def repositories(doc):
    """[{path, repository, visibility}] in manifest order, the rows that stay inside the workspace."""
    return [{"path": r["path"], "repository": r["repository"], "visibility": r.get("visibility", "public")}
            for r in doc.get("repository", []) if isinstance(r, dict) and _inside(r.get("path"))
            and isinstance(r.get("repository"), str) and _REPOSITORY.fullmatch(r["repository"])]


def overlay(doc):
    """The private overlay the public manifest names, {path, repository}, or None."""
    o = doc.get("overlay")
    if isinstance(o, dict) and _inside(o.get("path")) and isinstance(o.get("repository"), str):
        return {"path": o["path"], "repository": o["repository"]}
    return None


def former(doc):
    """{former repository name: workspace folder} from [[former]], the paths that stay inside the workspace."""
    return {f["name"]: f["path"] for f in doc.get("former", []) if isinstance(f, dict)
            and isinstance(f.get("name"), str) and _inside(f.get("path"))}


def legacy_tsv(doc):
    """The repos.tsv a manifest generates for the readers that have not moved yet: `path<TAB>repository` rows."""
    return "path\trepository\n" + "".join(f"{r['path']}\t{r['repository']}\n" for r in repositories(doc))


def read_legacy(path, visibility="public"):
    """[{path, repository, visibility}] from a repos.tsv (a header line, then `path<TAB>owner/repository`); a row
    whose path leaves the workspace or whose repository is not owner/name is dropped."""
    out = []
    for line in pathlib.Path(path).read_text(encoding="utf-8").splitlines()[1:]:
        cols = [c.strip() for c in line.split("\t")]
        if len(cols) >= 2 and _inside(cols[0]) and _REPOSITORY.fullmatch(cols[1]):
            out.append({"path": cols[0], "repository": cols[1], "visibility": visibility})
    return out


def lists(ws):
    """The workspace's repository lists, the public one first, then each private overlay's: at each place its
    manifest.toml when it is a workspace manifest, else its repos.tsv. Overlays are private/<name>/ folders; the
    public list may still be found at the root only. Returns [(file, kind)] with kind `public` or `overlay`."""
    ws = pathlib.Path(ws)
    out = []
    top = _list_in(ws)
    if top:
        out.append((top, "public"))
    folders = sorted({p.parent for pat in (NAME, LEGACY) for p in ws.glob(f"*/*/{pat}")})
    for d in folders:
        f = _list_in(d)
        if f:
            out.append((f, "overlay"))
    return out


def _list_in(folder):
    m = folder / NAME
    if is_workspace_manifest(m):
        return m
    t = folder / LEGACY
    return t if t.is_file() else None


def entries(path, kind="public"):
    """[{path, repository, visibility}] of one list from `lists`: a manifest's repositories, or a repos.tsv's rows
    (public at the root, private in an overlay). A manifest that does not parse lists nothing."""
    path = pathlib.Path(path)
    if path.name == LEGACY:
        return read_legacy(path, "public" if kind == "public" else "private")
    try:
        return repositories(load(path))
    except (ManifestError, OSError, UnicodeDecodeError):
        return []
