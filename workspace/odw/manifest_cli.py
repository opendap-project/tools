"""odw manifest: check the workspace manifest and render the repos.tsv kept beside it for one release.

Usage: odw manifest check  [--workspace DIR] [--json]
       odw manifest render [--workspace DIR] [--check] [--dry-run] [--json]

`check` validates the public manifest (manifest.toml at the workspace root: public repositories under public/
only, the overlay it names, [[former]]) and each private overlay's (private/<name>/manifest.toml: private
repositories under private/ only), and that every repos.tsv beside a manifest is the one it generates.
`render` writes those repos.tsv files (`--check`: report the stale ones and write nothing). Both print
opendap.check-result/v1 with --json. Exit status: 0 pass, 1 a problem, 2 usage. Standard library only, Python 3.9.
Spec: workspace/docs/specs/workspace-manifest.md.
"""
import datetime as dt
import json
import os
import pathlib
import tempfile
import sys

from odw import clikit, manifest

TOOL = "odw manifest"
SCHEMA = "opendap.check-result/v1"
EXAMPLES = ["odw manifest check", "odw manifest check --json", "odw manifest render --check",
            "odw manifest render --dry-run --json"]


def manifests(ws):
    """[(manifest file, kind)]: the root's, then each private/<name>/manifest.toml that is a workspace manifest."""
    out = [(ws / manifest.NAME, "public")] if (ws / manifest.NAME).is_file() else []
    out += [(f, "overlay") for f in sorted(ws.glob(f"private/*/{manifest.NAME}")) if manifest.is_workspace_manifest(f)]
    return out


def _rel(ws, f):
    return str(pathlib.Path(f).relative_to(ws))


def check(ws):
    """[(id, verdict, message, path, line)] for every manifest of the workspace and its generated repos.tsv."""
    found = manifests(ws)
    if not found:
        return [("manifest.missing", "fail", f"no {manifest.NAME} at the workspace root", manifest.NAME, None)]
    results = []
    for f, kind in found:
        rel = _rel(ws, f)
        try:
            doc = manifest.load(f)
        except manifest.ManifestError as e:
            results.append((f"manifest.parse:{rel}", "fail", f"{rel}: {e.message}", rel, e.line))
            continue
        bad = manifest.problems(doc, kind)
        results += [(f"manifest.invalid:{rel}:{p.split(':')[0]}", "fail", f"{rel}: {p}", rel, None) for p in bad]
        if not bad:
            results.append((f"manifest.valid:{rel}", "pass", f"{rel}: {len(manifest.repositories(doc))} "
                            f"{kind} repositories", rel, None))
        results.append(_tsv_result(ws, f, doc))
    return results


def _tsv_result(ws, f, doc):
    tsv = f.parent / manifest.LEGACY
    rel = _rel(ws, tsv)
    if not tsv.is_file():
        return (f"manifest.tsv:{rel}", "pass", f"{rel}: absent (no reader left needs it)", rel, None)
    if tsv.read_text(encoding="utf-8") == manifest.legacy_tsv(doc):
        return (f"manifest.tsv:{rel}", "pass", f"{rel}: generated from {_rel(ws, f)}", rel, None)
    return (f"manifest.tsv:{rel}", "fail", f"{rel}: stale; odw manifest render writes it", rel, None)


def render(ws, check_only, dry_run):
    """Write each manifest's repos.tsv: never from a manifest with problems, never through a link, and atomically
    (a temporary file in the same folder, then a rename)."""
    results = []
    for f, kind in manifests(ws):
        try:
            doc = manifest.load(f)
        except manifest.ManifestError as e:
            rel = _rel(ws, f)
            results.append((f"manifest.parse:{rel}", "fail", f"{rel}: {e.message}", rel, e.line))
            continue
        tsv, want = f.parent / manifest.LEGACY, manifest.legacy_tsv(doc)
        rel = _rel(ws, tsv)
        bad = manifest.problems(doc, kind)
        if bad:
            results.append((f"manifest.tsv:{rel}", "fail", f"{rel}: not written, {_rel(ws, f)} has problems "
                            f"(odw manifest check): {bad[0]}", rel, None))
            continue
        top, folder = pathlib.Path(ws).resolve(), f.parent.resolve()
        if tsv.is_symlink() or not (folder == top or top in folder.parents):
            results.append((f"manifest.tsv:{rel}", "fail", f"{rel}: a link, or outside the workspace; not written",
                            rel, None))
            continue
        if tsv.is_file() and tsv.read_text(encoding="utf-8") == want:
            results.append((f"manifest.tsv:{rel}", "pass", f"{rel}: current", rel, None))
        elif check_only:
            results.append((f"manifest.tsv:{rel}", "fail", f"{rel}: stale or missing", rel, None))
        elif dry_run:
            results.append((f"manifest.tsv:{rel}", "info", f"{rel}: would write", rel, None))
        else:
            fd, tmp = tempfile.mkstemp(prefix=".repos.tsv.", dir=f.parent)
            with os.fdopen(fd, "w", encoding="utf-8") as out:
                out.write(want)
            os.chmod(tmp, 0o644)
            os.replace(tmp, tsv)
            results.append((f"manifest.tsv:{rel}", "pass", f"{rel}: written", rel, None))
    return results


def document(ws, results):
    return {"schema": SCHEMA, "tool": {"name": TOOL}, "subject": {"repo": "workspace", "path": str(ws)},
            "generated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "results": [{"id": i, "verdict": v, "message": m,
                         "location": {"path": p, **({"line": n} if n else {})}} for i, v, m, p, n in results]}


def parser():
    p = clikit.Parser(prog=TOOL, summary=clikit.summary("manifest"), examples=EXAMPLES)
    sub = p.add_subparsers(dest="verb", required=True, parser_class=clikit.Parser)
    for verb, what in (("check", "validate the manifests and their repos.tsv"),
                       ("render", "write the repos.tsv beside each manifest")):
        s = sub.add_parser(verb, help=what)
        s.add_argument("--workspace", help="the workspace root (default: the one holding the current folder)")
        s.add_argument("--json", action="store_true", help=f"print {SCHEMA}")
        if verb == "render":
            s.add_argument("--check", action="store_true", help="report stale files; write nothing")
            s.add_argument("--dry-run", action="store_true", help="say what it would write; write nothing")
    return p


def run(argv):
    a = parser().parse_args(argv)
    ws = pathlib.Path(a.workspace) if a.workspace else clikit.workspace_root()
    if ws is None:
        raise clikit.no_workspace(TOOL)
    results = check(ws) if a.verb == "check" else render(ws, a.check, a.dry_run)
    if a.json:
        print(json.dumps(document(ws, results), ensure_ascii=False))
    else:
        for _, v, m, _, _ in results:
            if v not in ("pass",):
                print(f"{v}: {m}")
    for _, v, m, _, _ in results:
        if v == "fail":
            print(f"{TOOL}: {m}", file=sys.stderr)
    return 1 if any(v == "fail" for _, v, _, _, _ in results) else 0


def main(argv=None):
    return clikit.main(TOOL, run, sys.argv[1:] if argv is None else argv)


if __name__ == "__main__":
    sys.exit(main())
