"""odw sync: per-folder copies of root config (HL-32).

A root keeps one `.gitignore`, `.gitattributes`, `REUSE.toml`, `.pre-commit-config.yaml` and `.claude/`. The
`[nested]` table of sync.toml names the repositories (`repos`, globs over workspace manifest paths) and the config `names`
checked; a tracked copy of one inside a folder of such a repository is drift, `nested`, unless an `[[nested.allow]]`
entry (`repos`, `paths` globs from the repository root, a `reason`) keeps it. --apply never moves or deletes one:
hoisting a copy into the root file needs a proof that nothing changes, so the drift stays until it is done by hand.
Spec: docs/specs/workspace-sync.md.
"""
import fnmatch
import pathlib
import tomllib

from odw import audit, clikit

TEMPLATE = "root config"
NAMES = (".gitignore", ".gitattributes", "REUSE.toml", ".pre-commit-config.yaml", ".claude/")


def _config(templates):
    nested = tomllib.loads((pathlib.Path(templates) / "sync.toml").read_text()).get("nested")
    if not nested:
        return None
    bad = [n for n in nested.get("names", []) if n not in NAMES]
    if bad:
        raise clikit.CliError("sync.invalid", f"[nested] names {', '.join(bad)}: not a root config name",
                              f"the names are {', '.join(NAMES)}", "odw sync --check --json")
    return nested


def _glob(path, pattern):
    """fnmatch over the path from the repository root (`*` crosses `/`); `**/` also matches no folder."""
    return fnmatch.fnmatch(path, pattern) or fnmatch.fnmatch(path, pattern.replace("**/", ""))


def _copy(path, names):
    """The nested copy a tracked path is part of (a file, or a `.claude/` folder), or None."""
    parts = pathlib.PurePosixPath(path).parts
    if ".claude/" in names and ".claude" in parts[1:-1]:
        return "/".join(parts[:parts.index(".claude", 1) + 1]) + "/"
    if len(parts) > 1 and parts[-1] in names:
        return path
    return None


def drift(ws, templates, repos, make):
    """make(repo, target) → a Drift, for every tracked, present, not allowed copy in the repositories configured."""
    cfg = _config(templates)
    if cfg is None:
        return []
    ws, out = pathlib.Path(ws), []
    for r in repos:
        if not any(fnmatch.fnmatch(r, g) for g in cfg.get("repos", [])):
            continue
        allowed = [p for a in cfg.get("allow", []) if any(fnmatch.fnmatch(r, g) for g in a.get("repos", []))
                   for p in a.get("paths", [])]
        seen = set()
        for f in audit.tracked(ws / r):
            copy = _copy(f, cfg.get("names", []))
            if copy is None or copy in seen or not (ws / r / f).exists() or any(_glob(f, p) for p in allowed):
                continue
            seen.add(copy)
            out.append(make(r, copy))
    return sorted(out, key=lambda d: (d.repo, d.target))
