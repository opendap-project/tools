"""odw sync: shared boilerplate rendered from the workspace templates.

Usage: odw sync [--workspace DIR] [--templates DIR] (--check [--repo PATH] | --apply [--dry-run]) [--json]

`<templates>/sync.toml` (opendap.sync/v1) lists [[file]] entries: a `template` path, the `target` path inside each
repository, the repository globs it applies to (`repos`, over the paths in every workspace manifest) and `when`: `always`
(the file must exist and match) or `present` (it must match where a repository has it). [[generated]] entries render a `target` per repository
from a workspace `source` with a named `generator` (`codeowners`: .github/CODEOWNERS from owners.tsv, odw.owners;
`profile`: the organisation profile from its template, the manifest and the licensing policy, and `copy`: a workspace
file byte for byte, odw.profile);
`repos` may include `.`, the workspace repository. [[block]] entries keep one managed block in a file, made of
template fragments and generated ones (`generator = "odw-check"`: the odw check hooks of the repository's check roots,
odw.check_hooks), at the top, after a Markdown file's intro or, with `place = "end"`, last. A [nested] table reports
per-folder copies of root config (odw.sync_nested). --check reports every target that is missing or differs, and
every such copy (exit 1), only for one repository with --repo; --apply writes the targets, never a copy, and with --dry-run only names them. --json prints
opendap.check-result/v1: with --check each drift fails; with --apply each target written (or that would be) is
`info`. Default templates: <workspace>/templates. A trusted overlay's templates/sync.toml adds its own set for the
repositories its list names (odw.sync_sets).
Spec: docs/specs/workspace-sync.md.
"""
import dataclasses
import datetime as dt
import fnmatch
import json
import pathlib
import re
import shutil
import subprocess
import sys

from odw import audit, check_hooks, clikit, owners, profile, sync_nested, sync_sets, workspace

TOOL = "odw sync"


@dataclasses.dataclass
class Drift:
    repo: str
    target: str
    template: str
    state: str  # missing | differs | no-block | nested
    origin: object = dataclasses.field(default=None, compare=False)  # the template file a [[file]] drift copies


BEGIN = "{c} >>> odw sync: managed block from the workspace templates; edit them, not this block"
END = "{c} <<< odw sync"
# The markers odw sync wrote under its earlier name: still found, so a block they mark is reported and rewritten
# in place with the markers above (HL-119).
LEGACY = ("{c} >>> odapkit sync: managed block from the workspace templates; edit them, not this block",
          "{c} <<< odapkit sync")


def blocks(templates):
    return sync_sets.as_set(templates).manifest().get("block", [])


def _tracked(ws, repo):
    try:
        return audit.tracked(pathlib.Path(ws) / repo)
    except Exception:
        return []


def _markers(block):
    """The block's first and last lines: the target's comment syntax (`comment`, and `comment_end` for Markdown)."""
    c, e = block.get("comment", "#"), block.get("comment_end", "")
    tail = f" {e}" if e else ""
    return BEGIN.format(c=c) + tail, END.format(c=c) + tail


# The markers of a block in a `#`-comment file, such as .pre-commit-config.yaml (odw rename config renders one).
BLOCK_MARKERS = _markers({})


# Fragments rendered per repository from its tracked files instead of a template: (repository folder, files) → text.
FRAGMENTS = {"odw-check": check_hooks.render}


def _path_match(path, pattern):
    """fnmatch over the path from the repository root; a leading `**/` also matches at the root."""
    return fnmatch.fnmatch(path, pattern) or (pattern.startswith("**/") and fnmatch.fnmatch(path, pattern[3:]))


def _tracks(files, names, excepted):
    """Whether a tracked file's name matches one of `names`, its path matching none of `excepted`."""
    return any(fnmatch.fnmatch(pathlib.PurePosixPath(f).name, p) and not any(_path_match(f, x) for x in excepted)
               for f in files for p in names)


def render_block(ws, templates, repo, block):
    """The managed block for `repo`: the fragments whose `when_tracked` patterns match a tracked file (outside the
    fragment's `when_tracked_except` paths), and the generated fragments (`generator`) that render something for it.
    `templates` is a templates folder or a sync_sets.TemplateSet, where each fragment's template name resolves."""
    tset = sync_sets.as_set(templates)
    b, e = _markers(block)
    files = _tracked(ws, repo)
    parts = []
    for frag in block["fragment"]:
        pats = frag.get("when_tracked")
        if pats and not _tracks(files, pats, frag.get("when_tracked_except", [])):
            continue
        if "generator" in frag:
            if frag["generator"] not in FRAGMENTS:
                raise clikit.CliError("sync.invalid", f"unknown fragment generator {frag['generator']!r} in sync.toml",
                                      f"the fragment generators are {', '.join(FRAGMENTS)}", f"{TOOL} --check --json")
            text = FRAGMENTS[frag["generator"]](pathlib.Path(ws) / repo, files).strip("\n")
            if text:
                parts.append(text)
            continue
        parts.append(tset.template(frag["template"]).read_text().strip("\n"))
    if not parts:
        return None
    return b + "\n" + "\n\n".join(parts) + "\n" + e + "\n"


def _legacy_markers(block):
    c, e = block.get("comment", "#"), block.get("comment_end", "")
    tail = f" {e}" if e else ""
    return LEGACY[0].format(c=c) + tail, LEGACY[1].format(c=c) + tail


def _split(text, block):
    """(before, the block, after) of a file, its block marked by the current markers or the legacy ones."""
    for b, e in (_markers(block), _legacy_markers(block)):
        if b in text and e in text:
            i, j = text.index(b), text.index(e) + len(e)
            return text[:i], text[i:j] + "\n", text[j:].lstrip("\n")
    return None, None, text


def _merge(rendered, rest, c):
    """The block first, then the repository's own lines minus exact duplicates of block lines and empty headers."""
    inside = {l.rstrip("/") for l in rendered.splitlines() if l and not l.startswith(c)}
    lines = [l for l in rest.splitlines() if l.rstrip("/") not in inside or not l.strip()]
    out = []
    for k, l in enumerate(lines):
        if l.startswith(c):
            nxt = next((x for x in lines[k + 1:] if x.strip()), None)
            if nxt is None or nxt.startswith(c):
                continue
        if not l.strip() and (not out or not out[-1].strip()):
            continue
        out.append(l)
    tail = "\n".join(out).strip("\n")
    return rendered + ("\n" + tail + "\n" if tail else "")


def _after_intro(rendered, text):
    """Markdown: the block after the title and its first paragraph, minus lines of the rest that repeat the block's."""
    inside = {l for l in rendered.splitlines()[1:-1] if l.strip()}
    lines, out = [l for l in text.splitlines() if l not in inside], []
    for l in lines:
        if not l.strip() and (not out or not out[-1].strip()):
            continue
        out.append(l)
    k = next((i + 1 for i, l in enumerate(out) if l.startswith("# ")), 0)
    while k < len(out) and not out[k].strip():
        k += 1
    while k < len(out) and out[k].strip():
        k += 1
    head, tail = "\n".join(out[:k]).strip("\n"), "\n".join(out[k:]).strip("\n")
    return (head + "\n\n" if head else "") + rendered + ("\n" + tail + "\n" if tail else "")


def _compose(blk, want, text):
    prefix, current, rest = _split(text, blk)
    if blk.get("place", "top") == "end":
        # A YAML list the block continues (pre-commit's `repos:`): the block stays last.
        if current is not None:
            return prefix + want + ("\n" + rest if rest.strip() else "")
        return text.rstrip("\n") + "\n" + want
    if blk.get("place", "top") == "after-intro":
        if current is not None:
            return prefix + want + ("\n" + rest if rest.strip() else "")
        return _after_intro(want, text)
    return _merge(want, rest, blk.get("comment", "#"))


def _block_drift(ws, templates):
    out = []
    repos = [r for r in audit.repositories(ws) if (ws / r / ".git").exists()]
    for tset, blk in [(t, b) for t in sync_sets.sets(ws, templates) for b in t.manifest().get("block", [])]:
        for r in repos:
            if not tset.governs(r, blk["repos"], blk.get("exclude", [])):
                continue
            path = ws / r / blk["target"]
            want = render_block(ws, tset, r, blk)
            if want is None:
                continue
            if not path.exists():
                # A Markdown block lives inside the repository's own document; it never creates one.
                if blk.get("place", "top") == "top":
                    out.append((Drift(r, blk["target"], "block", "missing"), want, "", blk))
                continue
            text = path.read_text()
            _, current, _ = _split(text, blk)
            if current is None:
                out.append((Drift(r, blk["target"], "block", "no-block"), want, text, blk))
            elif current != want:
                out.append((Drift(r, blk["target"], "block", "differs"), want, text, blk))
    return out


# generator -> (load(workspace, source), render(data, repo) -> the target's text or bytes, None for no file)
GENERATORS = {"codeowners": (lambda ws, source: owners.read(source), owners.render),
              "profile": (profile.read, profile.render),
              "copy": (profile.read_copy, profile.render)}


def _same(path, want):
    return (path.read_bytes() if isinstance(want, bytes) else path.read_text()) == want


def _write(path, want):
    path.parent.mkdir(parents=True, exist_ok=True)
    (path.write_bytes if isinstance(want, bytes) else path.write_text)(want)


def _generated_drift(ws, templates, repos):
    """(Drift, wanted text) for every [[generated]] target that is missing or differs."""
    out = []
    for tset, g in [(t, g) for t in sync_sets.sets(ws, templates) for g in t.manifest().get("generated", [])]:
        if g.get("generator") not in GENERATORS:
            raise clikit.CliError("sync.invalid", f"unknown generator {g.get('generator')!r} in sync.toml",
                                  f"the generators are {', '.join(GENERATORS)}", f"{TOOL} --check --json")
        load, render = GENERATORS[g["generator"]]
        if not (ws / g["source"]).is_file():
            raise clikit.CliError("sync.source_missing", f"no {ws / g['source']} (the source of {g['target']})",
                                  "a [[generated]] entry renders from a file at the workspace root",
                                  f"git -C {ws} pull --ff-only", status=2)
        data = load(ws, ws / g["source"])
        for r in owners.candidates(ws, repos):
            if not tset.governs(r, g["repos"], g.get("exclude", [])):
                continue
            want = render(data, r)
            path = ws / r / g["target"]
            if want is None:
                continue
            if not path.exists():
                out.append((Drift(r, g["target"], f"generated {g['source']}", "missing"), want))
            elif not _same(path, want):
                out.append((Drift(r, g["target"], f"generated {g['source']}", "differs"), want))
    return out


def check(ws, templates):
    ws, templates = pathlib.Path(ws), pathlib.Path(templates)
    repos = [r for r in audit.repositories(ws) if (ws / r / ".git").exists()]
    out = []
    for tset, e in [(t, e) for t in sync_sets.sets(ws, templates) for e in t.manifest().get("file", [])]:
        origin = tset.template(e["template"])
        want = origin.read_bytes()
        for r in repos:
            if not tset.governs(r, e["repos"], e.get("exclude", [])):
                continue
            path = ws / r / e["target"]
            if not path.exists():
                if e.get("when", "always") == "always":
                    out.append(Drift(r, e["target"], e["template"], "missing", origin))
            elif path.read_bytes() != want:
                out.append(Drift(r, e["target"], e["template"], "differs", origin))
    return (out + [d for d, *_ in _block_drift(ws, templates)] + [d for d, _ in _generated_drift(ws, templates, repos)]
            + _hook_drift(ws, repos) + _nested_drift(ws, templates, repos))


def _nested_drift(ws, templates, repos):
    """A per-folder copy of root config ([nested] in sync.toml, odw.sync_nested): reported, never repaired."""
    out = []
    for tset in sync_sets.sets(ws, templates):
        mine = [r for r in repos if tset.scope is None or r in tset.scope]
        out += sync_nested.drift(ws, tset.dir, mine, lambda r, target: Drift(r, target, sync_nested.TEMPLATE, "nested"))
    return out


HOOK_TYPES = ("pre-commit", "pre-push")


def _hook_path(repo_dir, kind="pre-commit"):
    """The repository's `kind` hook file, also for a linked worktree (whose .git is a file)."""
    r = subprocess.run(["git", "rev-parse", "--git-path", f"hooks/{kind}"], cwd=repo_dir,
                       capture_output=True, text=True, env=audit.git_env())
    p = pathlib.Path(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else pathlib.Path(f".git/hooks/{kind}")
    return p if p.is_absolute() else repo_dir / p


def _hook_types(config):
    """The hook types a .pre-commit-config.yaml needs installed: pre-commit always, pre-push when a hook or the
    default stages name it (`pre-commit install` alone installs only pre-commit, HL-83)."""
    text = config.read_text(errors="replace")
    return [t for t in HOOK_TYPES if t == "pre-commit" or re.search(rf"^\s*(default_)?stages:.*\b{t}\b", text, re.M)]


def _hook_drift(ws, repos):
    """A repository with a .pre-commit-config.yaml but a hook type it needs not installed runs those checks never
    (a fresh clone carries no hooks)."""
    out = []
    for r in repos:
        config = ws / r / ".pre-commit-config.yaml"
        if config.is_file():
            out += [Drift(r, f".git/hooks/{t}", f"pre-commit install --hook-type {t}", "missing")
                    for t in _hook_types(config) if not _hook_path(ws / r, t).is_file()]
    return out


def apply(ws, templates):
    ws, templates = pathlib.Path(ws), pathlib.Path(templates)
    changed = []
    for d, want, text, blk in _block_drift(ws, templates):
        (ws / d.repo / d.target).write_text(_compose(blk, want, text))
        changed.append(d)
    for d, want in _generated_drift(ws, templates, audit.repositories(ws)):
        _write(ws / d.repo / d.target, want)
        changed.append(d)
    for d in check(ws, templates):
        if d.template in ("block", sync_nested.TEMPLATE) or d.template.startswith("generated "):
            continue
        if d.template.startswith("pre-commit install"):
            if shutil.which("pre-commit"):
                subprocess.run(d.template.split(), cwd=ws / d.repo, capture_output=True)
                changed.append(d)
            continue
        path = ws / d.repo / d.target
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(d.origin.read_bytes())
        changed.append(d)
    return changed


def _message(d, verb):
    if d.state == "nested":
        return f"a per-folder copy of root config: hoist it into the root {pathlib.PurePosixPath(d.target).name}" \
               " or allow it in sync.toml [[nested.allow]]"
    return f"{verb}{d.state} ({d.template})"


def check_result(found, verdict, verb):
    results = [{"id": f"{d.repo}/{d.target}", "rule": f"sync {d.template}", "verdict": verdict,
                "message": _message(d, verb), "location": {"path": f"{d.repo}/{d.target}"}}
               for d in found]
    return {"schema": "opendap.check-result/v1", "tool": {"name": TOOL}, "subject": {"repo": "workspace"},
            "generated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "results": results}


def main(argv=None):
    return clikit.main(TOOL, _main, argv)


def _main(argv):
    ap = clikit.Parser(prog=TOOL, summary=clikit.summary("sync"),
                       description="Shared boilerplate from the workspace templates.",
                       examples=["odw sync --check --json", "odw sync --apply --dry-run", "odw sync --apply"])
    ap.add_argument("--workspace")
    ap.add_argument("--templates")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--apply", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="with --apply: name what it would write; write nothing")
    ap.add_argument("--repo", metavar="PATH", help="with --check: report only the repository at this workspace path "
                    "(its manifest path, `.` for the workspace), as its own pre-commit does")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    ws = pathlib.Path(args.workspace) if args.workspace else workspace.root()
    if ws is None:
        raise clikit.no_workspace(TOOL)
    templates = pathlib.Path(args.templates) if args.templates else ws / "templates"
    if not (templates / "sync.toml").is_file():
        raise clikit.CliError("templates.not_found", f"no {templates / 'sync.toml'}",
                              "the templates folder holds sync.toml (the workspace's templates/)",
                              f"{TOOL} --check --templates DIR", status=2)
    if args.repo and args.apply:
        raise clikit.CliError("sync.usage", "--repo goes with --check only", "--apply repairs the whole workspace",
                              f"{TOOL} --check --repo PATH", status=2)
    dry = args.apply and args.dry_run
    found = apply(ws, templates) if args.apply and not dry else check(ws, templates)
    if args.repo:
        found = [d for d in found if d.repo == args.repo.rstrip("/")]
    verb = "would write " if dry else "wrote " if args.apply else ""
    if args.json:
        print(json.dumps(check_result(found, "info" if args.apply else "fail", verb), indent=1))
    else:
        for d in found:
            print(f"{d.repo}/{d.target}: {_message(d, verb)}" if d.state == "nested"
                  else f"{verb}{d.repo}/{d.target}: {d.state} ({d.template})")
    return 1 if found and args.check else 0


if __name__ == "__main__":
    sys.exit(main())
