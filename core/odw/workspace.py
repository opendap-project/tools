"""The workspace: the folder that holds repos.tsv. One implementation for every maintainer tool.

A workspace found by walking up is trusted only when this user owns its repos.tsv, and a repository's row is
used only when it resolves (symlinks included) inside the workspace: a repos.tsv someone else wrote never
chooses which files a tool reads or writes.
"""
import os
import pathlib
import subprocess


def _owned(path):
    try:
        return os.stat(path).st_uid == os.getuid()
    except OSError:
        return False


def root(start=None):
    """The nearest folder at or above `start` (default: the current folder) that holds a repos.tsv this user owns,
    or None. ODAP_WORKSPACE_DIR overrides the search."""
    env = os.environ.get("ODAP_WORKSPACE_DIR")
    if env:
        return pathlib.Path(env)
    d = pathlib.Path(start or os.getcwd()).resolve()
    for p in (d, *d.parents):
        if (p / "repos.tsv").is_file():
            return p if _owned(p / "repos.tsv") else None
    return None


def state_dir(start=None):
    """<workspace>/.state, where runtime coordination (claims) lives outside git; None outside a workspace."""
    r = root(start)
    return r / ".state" if r else None


def repo_dir(name, start=None):
    """Repository `name`'s checkout: ODAP_<NAME>_DIR, else its repos.tsv row when the folder exists inside the
    workspace (after resolving symlinks); None otherwise."""
    env = os.environ.get("ODAP_" + name.upper().replace("-", "_") + "_DIR")
    if env:
        return pathlib.Path(env)
    ws = root(start)
    if not ws:
        return None
    top = ws.resolve()
    for line in (ws / "repos.tsv").read_text().splitlines()[1:]:
        path, _, slug = line.partition("\t")
        if slug.strip().split("/")[-1] != name:
            continue
        full = (ws / path).resolve()
        if full.is_dir() and top in full.parents:
            return ws / path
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
    """Repository `name`'s checkout (repo_dir), required to be at `tag`: the one copy in the workspace a
    consumer reads (D-LIBS-PIN). Raises clikit.CliError with the command that fixes it."""
    from odw import clikit
    repo = repo_dir(name, start)
    var = "ODAP_" + name.upper().replace("-", "_") + "_DIR"
    if not repo or not (repo / ".git").exists():
        raise clikit.CliError("workspace.repo_not_found", f"no {name} checkout",
                              f"set {var}, or add {name} to the workspace (its repos.tsv row)",
                              "scripts/bootstrap.sh (workspace root)", status=2)
    want = _git(repo, "rev-parse", "--verify", "-q", f"refs/tags/{tag}^{{commit}}")
    if not want:
        raise clikit.CliError("workspace.pin_unknown", f"{name} has no tag {tag}",
                              f"the consumer pins {name} {tag}; this checkout does not know it yet",
                              f"git -C {repo} fetch --tags", status=2)
    have = _git(repo, "rev-parse", "HEAD")
    if have != want:
        at = _git(repo, "describe", "--tags", "--always", "HEAD") or have
        raise clikit.CliError("workspace.pin_mismatch", f"{name} is at {at}, the consumer pins {tag}",
                              f"the consumer reads {name} at the tag it records",
                              f"git -C {repo} checkout {tag}", status=1)
    return repo
