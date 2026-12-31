"""The one hash-verified fetch cache (HL-12): every tool that downloads a pinned file (part data, vendor models, a
pinned source or binary release) fetches it through here, into ~/.cache/opendap/<kind>/.

A download goes to <dest>.part and is installed at <dest> only when it verifies (its sha256, and the caller's own
check of its content); a file already at <dest> is verified before it is reused, and fetched again when it does not
match; check=True never downloads or writes. A link at <dest> is refused.

Usage (for shell callers):
    python3 core/odw/fetch.py URL --out PATH [--sha256 HEX] [--check] [--json] [--dry-run]

Prints the installed path (--json: opendap.fetch/v1). Exit status: 0 the file is in place and verified, 1 the
download failed or did not verify (a code, a hint and a fix on stderr), 2 usage error.
Standard library only (Python 3.11 or later).
"""
import hashlib
import json
import os
import pathlib
import re
import sys
import unicodedata
import urllib.request

if __package__ in (None, ""):  # run as a script: core/ on the path, so odw is importable
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

TOOL = "odw fetch"
SCHEMA = "opendap.fetch/v1"


def cache_root(kind):
    """~/.cache/opendap/<kind> (XDG_CACHE_HOME honoured)."""
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return pathlib.Path(base) / "opendap" / kind


def component(name):
    """`name` as one path component, or ValueError: never empty, never only dots, never with a separator."""
    if not name or not name.strip(".") or "/" in name or os.sep in name or "\0" in name:
        raise ValueError(f"not a single file or folder name: {name!r}")
    return name


def slug(text):
    """A path component from a display name or part number: runs of other characters become one '-'."""
    return component(re.sub(r"[^A-Za-z0-9._-]+", "-", text))


KEY = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")


def maker_key(name):
    """The manufacturer's key derived from its display name: lower-case kebab case, ASCII only (the libs part record's
    rule for a manufacturer with no library; tools parts/docs/specs/part-record.md)."""
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")


def part_path(key, mpn, filename, legacy=None):
    """Where a part's external file is cached: parts/<manufacturer key>/<mpn>/<file>; ValueError when the key is not
    one or a name would leave that folder.

    `legacy` is the manufacturer's display name: a cache filled before the folders followed the key (HL-60) named the
    folder after it, and the first use adopts that folder (see adopt_legacy)."""
    root = cache_root("parts")
    if not isinstance(key, str) or not KEY.fullmatch(key):
        raise ValueError(f"not a manufacturer key: {key!r}")
    path = root / key / slug(mpn) / component(filename)
    if root.resolve() not in path.resolve().parents:
        raise ValueError(f"{path} resolves outside {root}")
    if legacy:
        adopt_legacy(root, key, slug(legacy))
    return path


def adopt_legacy(root, key, old):
    """Move the display-name folder `old` to the key folder: a rename when the key folder does not exist (a case-only
    rename included), else a merge in which the key folder's own files win and the old folder's others move over.
    Names are compared as listed, so a case-insensitive file system that folds the two is handled."""
    if old == key or not root.is_dir():
        return
    names = set(os.listdir(root))
    if old not in names:
        return
    if key not in names:
        os.rename(root / old, root / key)
        return
    for dirpath, dirnames, filenames in os.walk(root / old, topdown=False):
        rel = pathlib.Path(dirpath).relative_to(root / old)
        for name in filenames:
            src, dst = pathlib.Path(dirpath) / name, root / key / rel / name
            if dst.exists() or src.is_symlink():
                src.unlink()
            else:
                dst.parent.mkdir(parents=True, exist_ok=True)
                os.replace(src, dst)
        pathlib.Path(dirpath).rmdir()


def sha256_of(data):
    return hashlib.sha256(data).hexdigest()


def _read(path):
    with open(path, "rb") as f:
        return f.read()


def fetch(url, dest, sha256=None, check=False, validate=None, user_agent="opendap-fetch", timeout=120):
    """Put the file at `url` at `dest`, verified. Returns a dict: status ('cached', 'downloaded', 'missing',
    'hash-mismatch' or 'error'), path, and sha256 (of the file found or downloaded) or error.

    validate(data) returns None when the content is acceptable, or the reason it is not (a moved page served as
    HTML, an empty body); a rejected download is removed. Without sha256, a download is installed and its digest
    reported, so it can be recorded."""
    dest = pathlib.Path(dest)
    out = {"path": str(dest)}
    if dest.is_symlink():
        return dict(out, status="error", error="the destination is a link; refusing to write through it")
    if dest.is_file():
        digest = sha256_of(_read(dest))
        if sha256 is None or digest == sha256:
            return dict(out, status="cached", sha256=digest)
        if check:
            return dict(out, status="hash-mismatch", sha256=digest)
    elif check:
        return dict(out, status="missing")
    part = dest.with_name(dest.name + ".part")
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(url, headers={"User-Agent": user_agent})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read()
    except (OSError, ValueError) as e:
        return dict(out, status="error", error=str(e))
    problem = validate(data) if validate else None
    digest = sha256_of(data)
    if problem or (sha256 is not None and digest != sha256):
        part.unlink(missing_ok=True)
        if problem:
            return dict(out, status="error", error=problem)
        return dict(out, status="hash-mismatch", sha256=digest)
    fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(part, dest)
    return dict(out, status="downloaded", sha256=digest)


def _main(argv):
    from odw import clikit

    p = clikit.Parser(prog=TOOL, summary="Fetch a pinned file into the hash-verified cache",
                      description=__doc__.split("\n\n", 1)[1],
                      examples=["python3 core/odw/fetch.py https://example.org/a.tar.gz --out /tmp/a.tar.gz "
                                "--sha256 HEX --dry-run"])
    p.add_argument("url")
    p.add_argument("--out", required=True)
    p.add_argument("--sha256")
    p.add_argument("--check", action="store_true", help="verify what is cached; download nothing")
    p.add_argument("--json", action="store_true")
    p.add_argument("--dry-run", action="store_true", help="name the download and write nothing")
    a = p.parse_args(argv)
    if a.sha256 is not None and not re.fullmatch(r"[0-9a-f]{64}", a.sha256):
        raise clikit.CliError("input.invalid", f"not a sha256: {a.sha256}", "64 lowercase hex digits",
                              f"{TOOL} --help", 2)
    if a.dry_run:
        print(f"{TOOL}: would fetch {a.url} to {a.out}" + (f" (SHA-256 {a.sha256})" if a.sha256 else ""),
              file=sys.stderr)
        return 0
    r = fetch(a.url, a.out, sha256=a.sha256, check=a.check)
    name = os.path.basename(a.out)
    if r["status"] == "hash-mismatch":
        raise clikit.CliError("download.checksum", f"{name}: SHA-256 {r['sha256']} is not the pinned {a.sha256}",
                              "the file is not the pinned release; nothing was installed", f"curl -I {a.url}")
    if r["status"] == "missing":
        raise clikit.CliError("file.missing", f"{name} is not cached", "--check downloads nothing",
                              f"{TOOL} {a.url} --out {a.out}")
    if r["status"] == "error":
        raise clikit.CliError("download.failed", f"could not fetch {a.url}: {r['error']}",
                              "check the network and the URL", f"curl -I {a.url}")
    print(json.dumps(dict(r, schema=SCHEMA, ok=True)) if a.json else r["path"])
    return 0


if __name__ == "__main__":
    from odw import clikit as _clikit

    sys.exit(_clikit.main(TOOL, _main))
