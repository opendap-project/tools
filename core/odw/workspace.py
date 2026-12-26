"""The workspace: the folder that holds repos.tsv. One implementation for every maintainer tool.

A workspace found by walking up is trusted only when this user owns its repos.tsv, and a repository's row is
used only when it resolves (symlinks included) inside the workspace: a repos.tsv someone else wrote never
chooses which files a tool reads or writes.
"""
import os
import pathlib
import re
import stat
import subprocess

# A tag or repository name as a consumer may write it: one path component, no traversal, no revision syntax.
_PLAIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]*")


def _owned(path):
    """True when `path` itself (never a symlink's target) belongs to this user."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return not stat.S_ISLNK(st.st_mode) and st.st_uid == os.getuid()


def root(start=None):
    """The nearest folder at or above `start` (default: the current folder) that holds a repos.tsv this user owns,
    or None. ODAP_WORKSPACE_DIR overrides the search."""
    env = os.environ.get("ODAP_WORKSPACE_DIR")
    if env:
        return pathlib.Path(env)
    d = pathlib.Path(start or os.getcwd()).resolve()
    for p in (d, *d.parents):
        if (p / "repos.tsv").is_file():
            return p if _owned(p) and _owned(p / "repos.tsv") else None  # the folder and the list, never a link
    return None


class Row(tuple):
    """One repository row of a workspace list: its workspace path, its GitHub repository (owner/name) and the
    list it comes from."""
    __slots__ = ()

    def __new__(cls, path, repository, source):
        return tuple.__new__(cls, (path, repository, source))

    path = property(lambda self: self[0])
    repository = property(lambda self: self[1])
    source = property(lambda self: self[2])
    name = property(lambda self: self[1].rsplit("/", 1)[-1])


def lists(ws):
    """The workspace's repository lists: its own repos.tsv, then each overlay's (a repos.tsv two folders down,
    such as private/overlay/repos.tsv), the ones that exist."""
    ws = pathlib.Path(ws)
    return [f for f in [ws / "repos.tsv", *sorted(ws.glob("*/*/repos.tsv"))] if f.is_file()]


def rows(ws, overlays_only=False):
    """Every Row of the workspace's lists, in list order (the public list first). The rows only name
    repositories: use repo_dir to reach one, which checks where the row points."""
    out = []
    for f in lists(ws):
        if overlays_only and f.parent == pathlib.Path(ws):
            continue
        for line in f.read_text().splitlines()[1:]:
            cols = [c.strip() for c in line.split("\t")]
            if len(cols) >= 2 and cols[0] and cols[1]:
                out.append(Row(cols[0], cols[1], f))
    return out


def state_dir(start=None):
    """<workspace>/.state, where runtime coordination (claims) lives outside git; None outside a workspace."""
    r = root(start)
    return r / ".state" if r else None


def _overlay(ws, source, listed, name):
    """True when an overlay list may name repository `name`: a private overlay (private/<repo>/repos.tsv, never a
    public clone's file) that this user owns, for a repository the public list does not name."""
    return source.parent.parent == ws / "private" and _owned(source) and name not in listed


def repo_dir(name, start=None):
    """Repository `name`'s checkout: ODAP_<NAME>_DIR, else its row in the workspace's lists (the public repos.tsv,
    then a private overlay's, private/<repo>/repos.tsv, when this user owns it and the public list does not name the
    repository) when the folder exists inside
    the workspace (after resolving symlinks); None otherwise."""
    env = os.environ.get("ODAP_" + name.upper().replace("-", "_") + "_DIR")
    if env:
        return pathlib.Path(env)
    ws = root(start)
    if not ws:
        return None
    top, public = ws.resolve(), ws / "repos.tsv"
    listed = {r.name for r in rows(ws) if r.source == public}
    for r in rows(ws):
        if r.name != name or (r.source != public and not _overlay(ws, r.source, listed, name)):
            continue
        full = (ws / r.path).resolve()
        if full.is_dir() and top in full.parents:
            return ws / r.path
    return None


def consumed(component_toml):
    """{repository: tag} from a component.toml's [consumes] table (D-LIBS-PIN); {} without the file or table."""
    import tomllib  # here, so the module loads where odw.clikit must (Python 3.9)
    p = pathlib.Path(component_toml)
    if not p.is_file():
        return {}
    return {k: str(v) for k, v in tomllib.loads(p.read_text()).get("consumes", {}).items()}


def _git(repo, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=env)
    return r.stdout.strip() if r.returncode == 0 else None


def pinned_checkout(name, tag, start=None):
    """Repository `name` at `tag`: the one copy of it in the workspace that a consumer reads (D-LIBS-PIN).

    The repository's checkout (repo_dir) when it is at the tag. A checkout from repos.tsv that has moved on (the
    maintainers' working copy, usually on main) is not changed: the tag is read from a detached worktree of it,
    <workspace>/.state/pins/<name>@<tag>, made on first use. A checkout named by ODAP_<NAME>_DIR is the
    caller's choice and must be at the tag itself. Raises clikit.CliError with the command that fixes it."""
    from odw import clikit
    if not (_PLAIN.fullmatch(name) and _PLAIN.fullmatch(tag)) or ".." in tag:
        raise clikit.CliError("workspace.pin_invalid", f"{name} {tag!r} is not a plain repository and tag name",
                              "a pin names a repository and a release tag (letters, digits, . _ + -)",
                              "write the pin as the tag itself, e.g. libs = \"v0.3.13\"", status=2)
    var = "ODAP_" + name.upper().replace("-", "_") + "_DIR"
    repo = repo_dir(name, start)
    if not repo or not (repo / ".git").exists():
        raise clikit.CliError("workspace.repo_not_found", f"no {name} checkout",
                              f"set {var}, or add {name} to the workspace (its repos.tsv row)",
                              "scripts/bootstrap.sh (workspace root)", status=2)
    want = _git(repo, "rev-parse", "--verify", "-q", "--end-of-options", f"refs/tags/{tag}^{{commit}}")
    if not want:
        raise clikit.CliError("workspace.pin_unknown", f"{name} has no tag {tag}",
                              f"the consumer pins {name} {tag}; this checkout does not know it yet",
                              f"git -C {repo} fetch --tags", status=2)
    if _git(repo, "rev-parse", "HEAD") == want:
        return repo
    pin = None if os.environ.get(var) else _pin_worktree(repo, name, tag, want, start)
    if pin:
        return pin
    at = _git(repo, "describe", "--tags", "--always", "HEAD")
    raise clikit.CliError("workspace.pin_mismatch", f"{name} is at {at}, the consumer pins {tag}",
                          f"the consumer reads {name} at the tag it records; {var} names a checkout to use as is",
                          f"git -C {repo} checkout {tag}", status=1)


def _pin_worktree(repo, name, tag, want, start):
    """<workspace>/.state/pins/<name>@<tag>, a detached worktree of `repo` at `want`, made when missing; None when
    it cannot be made or is not at `want`. .state must be a folder this user owns, not a link."""
    state = state_dir(start)
    if not state or (state.exists() and (state.is_symlink() or not _owned(state))):
        return None
    pins = state / "pins"
    path = pins / f"{name}@{tag}"
    if pins.is_symlink() or path.parent != pins:
        return None
    if not path.exists():
        pins.mkdir(parents=True, exist_ok=True)
        if pins.resolve() != state.resolve() / "pins":
            return None
        _git(repo, "worktree", "prune")
        _git(repo, "worktree", "add", "--detach", str(path), want)
    if path.is_symlink() or not (path / ".git").exists():
        return None
    return path if _git(path, "rev-parse", "HEAD") == want else None
