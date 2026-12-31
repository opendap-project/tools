"""odw docs: the docs gates and the generated docs index.

Usage:
    odw docs check [--strict] [--json] PATH...   Markdown files or folders
    odw docs index DOCS_DIR [--readme R] [--check | --dry-run]   the table between <!-- index:start --> and
                                                     <!-- index:end -->
    odw docs changelog COMPONENT... [--check | --dry-run]   COMPONENT/CHANGELOG.md from the repository's tags,
                                                     the component's ADRs and its specs' Version items
    odw docs rfc-status [--workspace DIR] [--write DIR [--dry-run]] [--json]   which affected repositories
                                                     recorded each RFC
    odw docs adr [--json] ADR_DIR...                 each ADR's front matter against opendap.adr-front-matter/v1,
                                                     numbering, amendments kept out of the body, reciprocal links

Errors: broken relative links, relative links that leave the repository (links between repositories are GitHub
URLs), links from a public repository to a private one (names from the private overlay's manifest), lower-case project terms outside
code. Warnings (errors with --strict): working-note phrases outside an `## Open items` section (a private repository's `plans/` folders hold
them freely), a status outside the vocabulary (draft, accepted, confirmed, superseded, withdrawn, implemented). The header is the bullet list of
`**Key:**` items right after the title. check --json prints opendap.check-result/v1 (an error fails, a warning
warns); rfc-status --json prints opendap.rfc-status/v1; --dry-run names the file it would write. Exit status: 0 clean, 1 findings that fail, 2 usage. rfc-status
(odw.rfcstatus) fails when an accepted or implemented RFC has an affected repository that has not recorded it.
Spec: docs/specs/docs-gates.md.
"""
import dataclasses
import datetime as dt
import json
import os
import pathlib
import re
import sys

from odw import changelog, clikit, rfcstatus, workspace

TOOL = "odw docs"

LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
GITHUB_REPO = re.compile(r"https://github\.com/opendap-project/([A-Za-z0-9._-]+)")
TERMS = {re.compile(r"\bopen source\b"): "Open Source", re.compile(r"\bopen hardware\b"): "Open Hardware",
         re.compile(r"\bdigital audio player\b"): "Digital Audio Player"}
WORKING = re.compile(r"\b(for now|not started|TODO|FIXME|will take this over)\b", re.I)
# "next step" is a working note only when it announces the doc's own next step ("Next step: ...",
# "the next step is ..."); "the reason and the next step" is UI wording about what a message tells the user.
NEXT_STEP_NOTE = re.compile(r"(?:^\W*|\b)(next steps?)(?=\s*:|\s+(?:is|are|will|would)\b)", re.I)
QUOTED = re.compile(r"\"[^\"]*\"|\u201c[^\u201d]*\u201d")
STATUS_WORDS = ("draft", "accepted", "confirmed", "superseded", "withdrawn", "implemented")
HEADER_ITEM = re.compile(r"^- \*\*([^*:]+):\*\* ?(.*)$")
INDEX_START, INDEX_END = "<!-- index:start -->", "<!-- index:end -->"


@dataclasses.dataclass
class Finding:
    path: str
    line: int
    rule: str
    severity: str
    message: str


def header(text):
    """The `- **Key:** value` items right after the first heading, keys lower-cased."""
    out, seen_title = {}, False
    for line in text.splitlines():
        if not seen_title:
            seen_title = line.startswith("# ")
            continue
        if not line.strip() and not out:
            continue
        m = HEADER_ITEM.match(line)
        if not m:
            break
        out[m.group(1).strip().lower()] = m.group(2).strip()
    return out


def _strip_code(line):
    return re.sub(r"`[^`]*`", "", line)


def _working_note(line):
    """The working-note phrase in a line, ignoring quoted wording; None when there is none."""
    unquoted = QUOTED.sub("", line)
    m = WORKING.search(unquoted) or NEXT_STEP_NOTE.search(unquoted)
    return m.group(1) if m else None


def private_repo_names(ws):
    return {r.name for r in workspace.rows(ws, overlays_only=True)} if ws else set()


def private_repo_paths(ws):
    return {r.path for r in workspace.rows(ws, overlays_only=True)} if ws else set()


def is_private_root(root, private_paths):
    """True when the repository at `root` is one of `private_paths` (resolved), or a linked worktree of one: its
    `.git` file names a gitdir whose `commondir` is that repository's `.git`."""
    root = pathlib.Path(root)
    if str(root.resolve()) in private_paths:
        return True
    dotgit = root / ".git"
    if not dotgit.is_file():
        return False
    text = dotgit.read_text().strip()
    if not text.startswith("gitdir:"):
        return False
    gitdir = (root / text[len("gitdir:"):].strip()).resolve()
    common = gitdir / "commondir"
    if not common.is_file():
        return False
    main_git = (gitdir / common.read_text().strip()).resolve()
    return str(main_git.parent) in private_paths


def _repo_root(path):
    for p in (path.parent, *path.parents):
        if (p / ".git").exists():
            return p
    return path.parent


def check_file(path, repo_root=None, private_repos=frozenset(), repo_is_private=False):
    path = pathlib.Path(path)
    repo_root = pathlib.Path(repo_root) if repo_root else _repo_root(path)
    text = path.read_text(errors="replace")
    rel = str(path)
    out, in_code, open_items = [], False, False
    # A private plan is where working notes belong (the finding's own advice): no working-note there.
    in_plan = repo_is_private and "plans" in pathlib.Path(os.path.relpath(path.resolve(), repo_root.resolve())).parts[:-1]
    for n, raw in enumerate(text.splitlines(), 1):
        if raw.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        if raw.startswith("## "):
            open_items = raw.strip().lower() == "## open items"
        line = _strip_code(raw)
        for target in LINK.findall(line):
            if target.startswith(("http://", "https://", "mailto:", "#")):
                m = GITHUB_REPO.match(target)
                if m and m.group(1) in private_repos and not repo_is_private:
                    out.append(Finding(rel, n, "private-link", "error", f"links the private repository {m.group(1)}"))
                continue
            dest = (path.parent / target.split("#")[0]).resolve()
            if not str(dest).startswith(str(repo_root.resolve())):
                out.append(Finding(rel, n, "cross-repo-link", "error", f"{target} leaves the repository: use its GitHub URL"))
            elif not dest.exists():
                out.append(Finding(rel, n, "link", "error", f"{target} does not exist"))
        for rx, right in TERMS.items():
            for m in rx.finditer(GITHUB_REPO.sub("", line)):
                out.append(Finding(rel, n, "term", "error", f"'{m.group(0)}' is written '{right}'"))
        note = None if open_items or in_plan else _working_note(line)
        if note:
            out.append(Finding(rel, n, "working-note", "warning",
                               f"working note '{note}': move it to ## Open items or a private plan"))
    status = header(text).get("status")
    if status is not None and not status.lower().startswith(STATUS_WORDS):
        out.append(Finding(rel, 1, "status", "warning", f"status '{status[:40]}' is outside the vocabulary {', '.join(STATUS_WORDS)}"))
    return out


def _title(text):
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return None


def render_index(docs_dir, readme=None):
    docs_dir = pathlib.Path(docs_dir)
    readme = pathlib.Path(readme) if readme else docs_dir / "README.md"
    text = readme.read_text()
    rows = ["| Document | Status |", "|---|---|"]
    for f in sorted(docs_dir.rglob("*.md")):
        if f == readme or f.name == "README.md" and f.parent.name == "requirements":
            continue
        t = f.read_text(errors="replace")
        status = header(t).get("status", "").replace("|", "/")
        link = pathlib.Path(os.path.relpath(f, readme.parent)).as_posix()
        rows.append(f"| [{(_title(t) or f.stem).replace('|', '/')}]({link}) | {status} |")
    a, b = text.index(INDEX_START), text.index(INDEX_END)
    return text[:a + len(INDEX_START)] + "\n" + "\n".join(rows) + "\n" + text[b:]


def index_is_current(docs_dir, readme=None):
    readme = pathlib.Path(readme) if readme else pathlib.Path(docs_dir) / "README.md"
    return readme.read_text() == render_index(docs_dir, readme)


SKIP_DIRS = frozenset({".git", "node_modules", "target", "vendor"})


def _files(paths):
    """Markdown under each path; not inside build trees, test fixtures (data, not docs) or a linked worktree below
    the path (a `.git` file: another task's copy of a repository that is checked on its own)."""
    for p in map(pathlib.Path, paths):
        if not p.is_dir():
            if p.suffix == ".md":
                yield p
            continue
        out = []
        for dirpath, dirnames, filenames in os.walk(p):
            d = pathlib.Path(dirpath)
            dirnames[:] = sorted(n for n in dirnames
                                 if n not in SKIP_DIRS and not n.endswith(".noindex")
                                 and not (n == "fixtures" and d.name == "tests")
                                 and not (d / n / ".git").is_file())
            out += [d / f for f in filenames if f.endswith(".md")]
        yield from sorted(out)


def check_result(findings, strict=False):
    """Findings as opendap.check-result/v1: an error fails, a warning warns (fails with --strict)."""
    results = [{"id": f"{f.path}:{f.line}#{f.rule}", "rule": f.rule,
                "verdict": "fail" if f.severity == "error" or strict else "warn", "message": f.message,
                "location": {"path": f.path, "line": f.line}} for f in findings]
    return {"schema": "opendap.check-result/v1", "tool": {"name": f"{TOOL} check"}, "subject": {"repo": "workspace"},
            "generated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "results": results}


def main(argv=None):
    return clikit.main(TOOL, _main, argv)


def _parser():
    ap = clikit.Parser(prog=TOOL, summary=clikit.summary("docs"), description="Docs gates and the docs index.",
                       examples=["odw docs check --strict docs/", "odw docs check --json README.md",
                                 "odw docs index docs --dry-run", "odw docs changelog board --check",
                                 "odw docs rfc-status --json", "odw docs adr board/docs/adr"])
    sub = ap.add_subparsers(dest="cmd", required=True, parser_class=clikit.Parser)
    ck = sub.add_parser("check")
    ck.add_argument("paths", nargs="+")
    ck.add_argument("--strict", action="store_true")
    ck.add_argument("--json", action="store_true")
    ix = sub.add_parser("index")
    ix.add_argument("docs_dir")
    mode = ix.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--dry-run", action="store_true", help="say whether the index would change; write nothing")
    ix.add_argument("--readme", help="the README that holds the index (default: DOCS_DIR/README.md)")
    cl = sub.add_parser("changelog")
    cl.add_argument("components", nargs="+", help="component folders (each with docs/)")
    cmode = cl.add_mutually_exclusive_group()
    cmode.add_argument("--check", action="store_true", help="exit 1 unless each CHANGELOG.md is current")
    cmode.add_argument("--dry-run", action="store_true", help="say whether each file would change; write nothing")
    rs = sub.add_parser("rfc-status")
    rs.add_argument("--workspace")
    rs.add_argument("--write", metavar="DIR", help="write DIR/rfc-application.toml")
    rs.add_argument("--dry-run", action="store_true", help="with --write: name the file and write nothing")
    rs.add_argument("--json", action="store_true")
    ad = sub.add_parser("adr")
    ad.add_argument("folders", nargs="+", help="docs/adr folders")
    ad.add_argument("--json", action="store_true")
    return ap


def _main(argv):
    args = _parser().parse_args(argv)
    if args.cmd == "rfc-status":
        return _rfc_status(args)
    if args.cmd == "changelog":
        return _changelog(args)
    if args.cmd == "adr":
        return _adr(args)
    if args.cmd == "index":
        d = pathlib.Path(args.docs_dir)
        readme = pathlib.Path(args.readme) if args.readme else d / "README.md"
        if args.check:
            if index_is_current(d, readme):
                return 0
            print(f"{readme} index is not current: run odw docs index {d}", file=sys.stderr)
            return 1
        if args.dry_run:
            state = "unchanged" if index_is_current(d, readme) else "changed"
            print(f"{TOOL}: would write {readme} ({state})", file=sys.stderr)
            return 0
        readme.write_text(render_index(d, readme))
        return 0
    ws = workspace.root()
    private = private_repo_names(ws)
    private_paths = {str((ws / p).resolve()) for p in private_repo_paths(ws)} if ws else set()
    findings = []
    for p in _files(args.paths):
        root = _repo_root(p.resolve())
        findings += check_file(p, repo_root=root, private_repos=private, repo_is_private=is_private_root(root, private_paths))
    failing = [f for f in findings if f.severity == "error" or args.strict]
    if args.json:
        print(json.dumps(check_result(findings, args.strict), ensure_ascii=False, indent=1))
    else:
        for f in findings:
            print(f"{f.path}:{f.line}: {f.severity}: {f.rule}: {f.message}")
    return 1 if failing else 0


def _adr(args):
    from odw import adr  # noqa: PLC0415 (adr imports this module)

    findings = []
    for d in map(pathlib.Path, args.folders):
        if not d.is_dir():
            raise clikit.CliError("input.invalid", f"{d} is not a folder", "ADR_DIR is a docs/adr folder",
                                  "odw docs adr --help", status=2)
        findings += adr.check_folder(d)
    if args.json:
        result = check_result(findings)
        result["tool"]["name"] = f"{TOOL} adr"
        print(json.dumps(result, ensure_ascii=False, indent=1))
    else:
        for f in findings:
            print(f"{f.path}:{f.line}: {f.severity}: {f.rule}: {f.message}")
    return 1 if findings else 0


def _changelog(args):
    stale = 0
    for c in map(pathlib.Path, args.components):
        if not (c / "docs").is_dir():
            raise clikit.CliError("input.invalid", f"{c} is not a component folder (no docs/ in it)",
                                  "COMPONENT is a folder with docs/: a repository root or a monorepo component",
                                  "odw docs changelog --help", status=2)
        path = c / "CHANGELOG.md"
        current = changelog.is_current(c)
        if args.check:
            if not current:
                stale += 1
                print(f"{path} is not current: run odw docs changelog {c}", file=sys.stderr)
        elif args.dry_run:
            print(f"{TOOL}: would write {path} ({'unchanged' if current else 'changed'})", file=sys.stderr)
        elif not current:
            changelog.write(c)
    return 1 if stale else 0


def _rfc_status(args):
    ws = pathlib.Path(args.workspace) if args.workspace else workspace.root()
    report = rfcstatus.status(ws) if ws else None
    if report is None:
        raise clikit.CliError("workspace.no_rfcs", "no workspace with an rfcs repository (manifest.toml)",
                              "run it inside a workspace whose manifest lists rfcs, or name one",
                              f"{TOOL} rfc-status --workspace DIR", status=2)
    if args.write:
        if args.dry_run:
            print(f"{TOOL}: would write {pathlib.Path(args.write) / 'rfc-application.toml'}", file=sys.stderr)
        else:
            rfcstatus.write(report, args.write)
    print(json.dumps({"schema": "opendap.rfc-status/v1", **report}, ensure_ascii=False, indent=1) if args.json
          else rfcstatus.render(report))
    return 1 if report["failing"] else 0


if __name__ == "__main__":
    sys.exit(main())
