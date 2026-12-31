#!/usr/bin/env python3
"""Fetch the external part files listed in libs parts/manifest.toml into the hash-verified cache
(~/.cache/opendap/parts/<manufacturer key>/<mpn>/, core/odw/fetch.py) and verify their sha256. The maker folder
is the manufacturer key of the entry's id (the derived key for an entry without one); a folder named after the
display name, from a cache filled before HL-60, is renamed or merged into it on first use.

  odw parts sync [MANIFEST] [--json] [--check] [--mpn MPN]...

MANIFEST defaults to parts/manifest.toml in the libs checkout (ODAP_LIBS_DIR, or the workspace's libs row).
--mpn limits the run to the entries of those parts (repeatable). --check downloads and writes nothing: it
verifies the files already cached and reports the others as "missing" (exit 1). --json prints
opendap.parts-sync/v1.

A file is installed only when it verifies: a download that does not match its sha256 is reported as
"hash-mismatch" and not kept, and a cached file that does not match is fetched again. Files without a sha256 in
the manifest are downloaded and their hash is printed, so it can be recorded. Empty downloads, and datasheets
that are not PDFs (a blocked or moved page), are reported as errors and not kept. Entries with an empty url (no
public file) are reported as "no-public-file". Exit code: 0 all verified, 1 a hash mismatch or download failure,
2 usage error.
"""
import json
import os
import sys
import tomllib

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.append(os.path.join(HERE, "..", "core"))  # core/: odw.fetch and odw.workspace (HL-12); last: never shadows
from odw import fetch, workspace  # noqa: E402

TOOL = "odw parts sync"


def usage_error(msg):
    print(f"{TOOL}: error input.invalid: {msg}\n  hint: the usage is in {TOOL} --help\n  fix: {TOOL} --help",
          file=sys.stderr)
    return 2


def content_problem(kind):
    def check(data):
        if not data:
            return "empty download (blocked or moved page)"
        if kind == "datasheet" and not data.startswith(b"%PDF-"):
            return "not a PDF (blocked or moved page)"
        return None
    return check


def maker_key(f):
    """The entry's manufacturer key: its id's first segment, the libs key the record already resolved (tools
    parts/docs/specs/part-record.md), else the key derived from the display name."""
    head = str(f.get("id", "")).split("/")[0]
    return head if fetch.KEY.fullmatch(head) else fetch.maker_key(f["manufacturer"])


def sync_file(f, check):
    """One manifest entry: its result row (mpn, kind, status, and path with sha256 or error)."""
    row = {"mpn": f["mpn"], "kind": f["kind"]}
    if not f.get("url"):
        return dict(row, status="no-public-file")
    name = os.path.basename(f["url"].split("?")[0]) or f"{f['kind']}.bin"
    try:
        dest = fetch.part_path(maker_key(f), f["mpn"], name, legacy=f["manufacturer"])
    except ValueError as e:
        return dict(row, status="error", error=str(e))
    r = fetch.fetch(f["url"], dest, sha256=f.get("sha256"), check=check, validate=content_problem(f["kind"]),
                    user_agent="opendap-parts-sync")
    if r["status"] == "cached" and not check:
        # A cached file without a recorded hash is still checked for content, as a download would be.
        problem = content_problem(f["kind"])(open(dest, "rb").read())
        if problem:
            return dict(row, status="error", path=str(dest), error=problem)
    return dict(row, **r)


def main(argv):
    if any(a in ("-h", "--help") for a in argv):
        print(__doc__.strip())
        return 0
    as_json, check = "--json" in argv, "--check" in argv
    mpns, args, it = set(), [], iter(argv)
    for a in it:
        if a == "--mpn":
            mpns.add(next(it, ""))
        elif a in ("--json", "--check"):
            pass
        elif a.startswith("-"):
            return usage_error(f"unknown flag {a}")
        else:
            args.append(a)
    if len(args) > 1:
        return usage_error("one MANIFEST at most")
    if args:
        manifest = args[0]
    else:
        libs = workspace.repo_dir("libs", HERE)
        if libs is None:
            print(f"{TOOL}: error repo.not_found: no libs checkout\n  hint: set ODAP_LIBS_DIR or run inside the "
                  f"workspace\n  fix: {TOOL} PATH/TO/libs/parts/manifest.toml", file=sys.stderr)
            return 2
        manifest = os.path.join(libs, "parts", "manifest.toml")
    try:
        files = tomllib.load(open(manifest, "rb")).get("file", [])
    except (OSError, tomllib.TOMLDecodeError) as e:
        return usage_error(f"cannot read {manifest}: {e}")
    if mpns:
        files = [f for f in files if f.get("mpn") in mpns]
    results = [sync_file(f, check) for f in files]
    ok = all(r["status"] in ("cached", "downloaded", "no-public-file") for r in results)
    if as_json:
        print(json.dumps({"schema": "opendap.parts-sync/v1", "items": results}))
    else:
        for r in results:
            print(f"{r['status']:15} {r['mpn']:28} {r['kind']:10} {r.get('sha256', r.get('error', ''))}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
