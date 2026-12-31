"""odw init, odw update, odw status: the workspace's clones, from its manifest (opendap.workspace-manifest/v1).

Usage: odw init   [--workspace DIR] [--public-only] [--dry-run] [--json]
       odw update [--workspace DIR] [--public-only] [--init] [--dry-run] [--json]
       odw status [--workspace DIR] [--public-only] [--json]

The repositories are the public manifest's, then the private overlay it names and, once that is cloned, the
overlay's own manifest. `init` clones what is missing; `update` fast-forwards each clean clone on a branch to its
upstream and reports the dirty, diverged and detached ones without touching them; `status` reads each clone's
branch, ahead/behind (against the last fetch) and dirty state. Nothing prompts: git runs with
GIT_TERMINAL_PROMPT=0, and a private repository your credentials cannot reach is `skipped`. ODAP_GIT_BASE replaces
https://github.com/ as the base of every remote (a mirror, or file:// fixtures in tests).

Runs on Python 3.9 with the standard library only: a fresh machine runs it through scripts/bootstrap.sh before
anything is installed. Spec: workspace/docs/specs/workspace-manifest.md.
"""
import json
import os
import re
import pathlib
import shutil
import subprocess
import sys

from odw import clikit, manifest

REPORT = "opendap.workspace-clones/v1"
STATUS = "opendap.workspace-status/v1"
FAILED = {"failed", "occupied"}
# The variables a hook exports that would point git at another repository.
_HOOK_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_COMMON_DIR",
              "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX", "GIT_NAMESPACE")
EXAMPLES = {
    "init": ["odw init", "odw init --public-only --json", "odw init --dry-run"],
    "update": ["odw update", "odw update --init --json", "odw update --dry-run"],
    "status": ["odw status", "odw status --json"],
}


def git_env():
    env = {k: v for k, v in os.environ.items() if k not in _HOOK_VARS}
    env.update(GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")
    env.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")
    return env


def git(*args, cwd=None):
    """(exit status, stdout, last stderr line) of one git call; never prompts, stdin closed."""
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, env=git_env(),
                       stdin=subprocess.DEVNULL)
    err = r.stderr.strip().splitlines()
    return r.returncode, r.stdout.strip(), err[-1] if err else ""


def remote(repository):
    base = os.environ.get("ODAP_GIT_BASE") or "https://github.com/"
    return f"{base.rstrip('/')}/{repository}.git"


_USERINFO = re.compile(r"([A-Za-z][A-Za-z0-9+.-]*://)[^/\s'\"]*@")  # up to the last @ before the path


def shown(text):
    """`text` with the user and password of every URL in it removed: a remote's credentials never reach a report."""
    return _USERINFO.sub(r"\1", str(text))


def contained(ws, rel):
    """True when workspace folder `rel` is reached through no link and stays inside the workspace, outside any
    `.git` folder: what is cloned, updated or read is always where the manifest says."""
    top = pathlib.Path(ws).resolve()
    here = top
    for part in pathlib.PurePosixPath(rel).parts:
        if part in (".", "..") or part.lower() == ".git":
            return False
        here = here / part
        if here.is_symlink():
            return False
    return top in here.resolve().parents


def workspace_dir(arg):
    ws = pathlib.Path(arg) if arg else clikit.workspace_root()
    if ws is None:
        raise clikit.CliError("workspace.not_found", "not inside a workspace (no manifest.toml here or above)",
                              "run it inside a workspace checkout, or name one", "odw init --workspace DIR",
                              status=2)
    found = manifest.lists(ws)
    if not found or found[0][1] != "public":
        raise clikit.CliError("manifest.not_found", f"no workspace manifest in {ws}",
                              "the workspace root holds manifest.toml (opendap.workspace-manifest/v1)",
                              f"git clone {remote('opendap-project/workspace')} {ws}", status=2)
    if found[0][0].name == manifest.NAME:
        try:
            doc = manifest.load(found[0][0])
        except manifest.ManifestError as e:
            raise clikit.CliError("manifest.invalid", f"{found[0][0]}:{e.line or '?'}: {e.message}",
                                  "the manifest is TOML (opendap.workspace-manifest/v1)",
                                  f"odw manifest check --workspace {ws}", status=2) from None
        bad = manifest.problems(doc)
        if bad:
            raise clikit.CliError("manifest.invalid", f"{found[0][0]}: {bad[0]}", f"{len(bad)} problem(s)",
                                  f"odw manifest check --workspace {ws}", status=2)
    return pathlib.Path(ws)


def public_rows(ws):
    """The public manifest's repositories, then the overlay it names (as a private row), or []."""
    top = manifest.lists(ws)[0][0]
    rows = manifest.entries(top, "public")
    over = manifest.overlay(manifest.load(top)) if top.name == manifest.NAME else None  # a repos.tsv names none
    return rows, ({**over, "visibility": "private"} if over else None)


def overlay_rows(ws, over):
    """The overlay's own list (its manifest.toml, else repos.tsv), without the overlay itself; [] when absent."""
    folder = ws / over["path"]
    for name in (manifest.NAME, manifest.LEGACY):
        f = folder / name
        if name == manifest.NAME and manifest.is_workspace_manifest(f):
            bad = manifest.problems(manifest.load(f), "overlay")
            if bad:  # an overlay manifest with problems names nothing to clone
                print(f"odw: {f}: {bad[0]} (odw manifest check); its repositories are not read", file=sys.stderr)
                return []
        if name == manifest.NAME and manifest.is_workspace_manifest(f) or name == manifest.LEGACY and f.is_file():
            # An overlay lists private repositories under private/ only (odw manifest check says why one is not).
            return [r for r in manifest.entries(f, "overlay") if r["path"] != over["path"]
                    and r["path"].startswith("private/") and r["visibility"] == "private"]
    return []


def walk(ws, public_only, act):
    """Run `act(row)` over every repository, the overlay's list read after the overlay itself was handled."""
    rows, over = public_rows(ws)
    items = [act(r) for r in rows]
    if over and not public_only:
        items.append(act(over))
        items += [act(r) for r in overlay_rows(ws, over)]
    return items


def item(row, status, detail="", **extra):
    return {"path": row["path"], "repository": row["repository"], "visibility": row["visibility"],
            "status": status, "detail": shown(detail), **extra}


OUTSIDE = "resolves outside the workspace (a link on its way); left as it is"


def is_clone(path):
    return (path / ".git").exists()


def hooks(path):
    """pre-commit's hooks in a clone, when pre-commit is installed and the clone configures it."""
    if shutil.which("pre-commit") and (path / ".pre-commit-config.yaml").is_file():
        subprocess.run(["pre-commit", "install"], cwd=path, capture_output=True, env=git_env(),
                       stdin=subprocess.DEVNULL)


def clone(ws, row, dry_run):
    path = ws / row["path"]
    if not contained(ws, row["path"]):
        return item(row, "occupied", OUTSIDE)
    if is_clone(path):
        if not dry_run:
            hooks(path)
        return item(row, "present")
    if path.exists() and any(path.iterdir()):
        return item(row, "occupied", f"{row['path']} exists and is not a git clone")
    url = remote(row["repository"])
    if row["visibility"] == "private":
        rc, _, err = git("ls-remote", "--heads", url)
        if rc:
            return item(row, "skipped", "no access")
    if dry_run:
        return item(row, "would-clone", url)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not contained(ws, row["path"]):  # checked again just before git writes: an earlier clone may add a link
        return item(row, "occupied", OUTSIDE)
    rc, _, err = git("clone", "-q", "--recurse-submodules", url, str(path))
    if rc:
        return item(row, "skipped" if row["visibility"] == "private" else "failed", err or f"git clone {url}")
    hooks(path)
    return item(row, "cloned", url)


def branch_state(path):
    """{branch, upstream, ahead, behind, dirty} of a clone, read only (ahead/behind against the last fetch)."""
    _, branch, _ = git("symbolic-ref", "-q", "--short", "HEAD", cwd=path)
    rc, upstream, _ = git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}", cwd=path)
    ahead = behind = None
    if branch and rc == 0:
        rc2, counts, _ = git("rev-list", "--left-right", "--count", "HEAD...@{upstream}", cwd=path)
        if rc2 == 0:
            ahead, behind = (int(n) for n in counts.split())
    _, changes, _ = git("status", "--porcelain", "--untracked-files=no", cwd=path)
    return {"branch": branch or None, "upstream": upstream if branch and rc == 0 else None,
            "ahead": ahead, "behind": behind, "dirty": bool(changes)}


def update(ws, row, dry_run, init):
    path = ws / row["path"]
    if not contained(ws, row["path"]):
        return item(row, "occupied", OUTSIDE)
    if not is_clone(path):
        if init:
            return clone(ws, row, dry_run)
        return item(row, "occupied" if path.exists() and any(path.iterdir()) else "missing",
                    "" if path.exists() else "odw init clones it")
    st = branch_state(path)
    if st["dirty"]:
        return item(row, "dirty", "tracked changes; left as it is", **st)
    if not st["branch"]:
        return item(row, "detached", "no branch checked out; left as it is", **st)
    if not st["upstream"]:
        return item(row, "no-upstream", f"{st['branch']} tracks no remote branch", **st)
    if not dry_run:
        rc, _, err = git("fetch", "-q", "--no-recurse-submodules", cwd=path)
        if rc:
            return item(row, "skipped" if row["visibility"] == "private" else "failed", err or "git fetch", **st)
        st = branch_state(path)
    if not st["behind"]:
        return item(row, "current", "", **st)
    if st["ahead"]:
        return item(row, "diverged", f"{st['ahead']} ahead, {st['behind']} behind; left as it is", **st)
    if dry_run:
        return item(row, "would-update", f"{st['behind']} behind (as of the last fetch)", **st)
    rc, _, err = git("merge", "-q", "--ff-only", "@{upstream}", cwd=path)
    if rc:
        return item(row, "failed", err or "git merge --ff-only", **st)
    return item(row, "updated", f"{st['behind']} commit(s)", **branch_state(path))


def status(ws, row):
    path = ws / row["path"]
    if not contained(ws, row["path"]):
        return item(row, "occupied", OUTSIDE, branch=None, upstream=None, ahead=None, behind=None, dirty=False)
    if not is_clone(path):
        return item(row, "occupied" if path.exists() and any(path.iterdir()) else "missing",
                    branch=None, upstream=None, ahead=None, behind=None, dirty=False)
    return item(row, "clone", **branch_state(path))


def parser(command):
    p = clikit.Parser(prog=f"odw {command}", summary=clikit.summary(command), examples=EXAMPLES[command])
    p.add_argument("--workspace", help="the workspace root (default: the one holding the current folder)")
    p.add_argument("--public-only", action="store_true", help="the public repositories only, not the overlay")
    p.add_argument("--json", action="store_true", help=f"print {STATUS if command == 'status' else REPORT}")
    if command != "status":
        p.add_argument("--dry-run", action="store_true", help="report what it would do; change nothing")
    if command == "update":
        p.add_argument("--init", action="store_true", help="also clone what is missing, as odw init does")
    return p


def text(items, command):
    lines = []
    for i in items:
        if command == "status":
            ab = "" if i["ahead"] is None else f"+{i['ahead']}/-{i['behind']}"
            where = i["branch"] or ("(detached)" if i["status"] == "clone" else i["status"])
            lines.append(f"{i['path']:<34} {where:<24} {ab:<10} {'dirty' if i['dirty'] else ''}".rstrip())
        else:
            lines.append(f"{i['status']:<13} {i['path']:<34} {i['detail']}".rstrip())
    return "\n".join(lines)


def run(command, argv):
    a = parser(command).parse_args(argv)
    ws = workspace_dir(a.workspace)
    if command == "init":
        items = walk(ws, a.public_only, lambda r: clone(ws, r, a.dry_run))
    elif command == "update":
        items = walk(ws, a.public_only, lambda r: update(ws, r, a.dry_run, a.init))
    else:
        items = walk(ws, a.public_only, lambda r: status(ws, r))
    if a.json:
        doc = {"schema": STATUS, "workspace": str(ws), "items": items} if command == "status" else \
            {"schema": REPORT, "command": command, "workspace": str(ws), "dry_run": a.dry_run, "items": items}
        print(json.dumps(doc, ensure_ascii=False))
    elif items:
        print(text(items, command))
    failed = [i for i in items if i["status"] in FAILED]
    for i in failed:
        print(f"odw {command}: {i['path']}: {i['status']}: {i['detail']}", file=sys.stderr)
    return 1 if failed and command != "status" else 0


def main(argv=None):
    """`argv[0]` is the command (init, update, status), the rest its arguments."""
    argv = sys.argv[1:] if argv is None else list(argv)
    if not argv or argv[0] not in EXAMPLES:
        return clikit.report("odw clones", clikit.CliError(
            "input.invalid", "the first argument is init, update or status", "the bin/ entries pass it",
            "odw init --help", status=2), "--json" in argv)
    return clikit.main(f"odw {argv[0]}", lambda rest: run(argv[0], rest), argv[1:])


if __name__ == "__main__":
    sys.exit(main())
