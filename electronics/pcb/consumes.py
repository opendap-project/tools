#!/usr/bin/env python3
"""The libs checkout a KiCad project reads: the tag its component pins (D-LIBS-PIN).

A component (a folder with a component.toml) pins the libs release it consumes:

    [consumes]
    libs = "v0.3.13"

Its KiCad projects reach libs through the path variable ${ODAP_LIBS_DIR} (library tables, 3D models) and its
rule manifests through `${ODAP_LIBS_DIR}/...` sources (odw dru compose). The workspace's one libs checkout is that
directory (odw.workspace.pinned_checkout): ODAP_LIBS_DIR when set, which must be at the pinned tag; else the libs
row of the workspace manifest, read at the tag through <workspace>/.state/pins/libs@<tag> when that working copy has moved on. The electronics wrappers (odw dru, the kicad-erc and kicad-drc hooks,
odw pcb fab) set ODAP_LIBS_DIR from here before KiCad runs.

In Python, expand() resolves ${KIPRJMOD} and ${ODAP_LIBS_DIR} in a KiCad path the same way for every tool that
reads one (renders, craft checks, variant copies).

Usage:
    consumes.py libs-dir PATH    print the pinned libs checkout for the component that holds PATH; print
                                 nothing when no component.toml above PATH pins libs
    consumes.py repo-dir NAME PATH
                                 the same for any repository the component consumes ([consumes] NAME), e.g.
                                 tools for a board whose scripts read tools' core/kicad; the pinned worktree
                                 is made on first use

Exit status: 0 found (or nothing pinned), 1 the checkout is not at the pinned tag, 2 usage error, no checkout
or an unknown tag.
"""
import os
import pathlib
import re
import sys

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "core"))  # odw core; last: core/tests never shadows a caller's tests

from odw import clikit, workspace  # noqa: E402

VAR = "ODAP_LIBS_DIR"
_VARIABLE = re.compile(r"\$\{([A-Za-z0-9_]+)\}")


def component_toml(path):
    """The nearest component.toml at or above PATH (a file or a folder), or None."""
    p = pathlib.Path(path).resolve()
    for d in ([p] if p.is_dir() else []) + list(p.parents):
        if (d / "component.toml").is_file():
            return d / "component.toml"
    return None


def repo_dir(name, path):
    """The pinned checkout of repository NAME for the component that holds PATH, or None when it pins none.
    Raises clikit.CliError when the checkout is missing or not at the tag."""
    ct = component_toml(path)
    tag = workspace.consumed(ct).get(name) if ct else None
    if not tag:
        return None
    return workspace.pinned_checkout(name, tag, start=str(ct.parent))


def libs_dir(path):
    """The pinned libs checkout of the component that holds PATH, or None when it pins none.
    Raises clikit.CliError when the checkout is missing or not at the tag."""
    return repo_dir("libs", path)


def kicad_env(path, env=None):
    """ENV (default os.environ) with ODAP_LIBS_DIR set to the component's pinned libs checkout, when it pins one."""
    out = dict(os.environ if env is None else env)
    d = libs_dir(path)
    if d:
        out[VAR] = str(d)
    return out


def libs_root(path, env=None):
    """The libs checkout a path variable ${ODAP_LIBS_DIR} under PATH names: the component's pinned checkout
    (libs_dir), else ODAP_LIBS_DIR from ENV (default os.environ) for a project outside any pinning component;
    None when neither names one."""
    d = libs_dir(path)
    if d:
        return str(d)
    return (os.environ if env is None else env).get(VAR) or None


def expand(text, project, names=None, env=None):
    """TEXT (a KiCad path: library URI, 3D model, drawing sheet, theme) with ${KIPRJMOD} as PROJECT (a project
    folder), ${ODAP_LIBS_DIR} as libs_root(PROJECT) and every other ${NAME} from NAMES (e.g. the project's text
    variables), repeated while variables name variables. Unknown variables stay as written; the libs lookup runs
    only when ${ODAP_LIBS_DIR} appears, and raises clikit.CliError as libs_dir does."""
    known = dict(names or {}, KIPRJMOD=str(project))
    for _ in range(5):
        if VAR in _VARIABLE.findall(text) and VAR not in known:
            known[VAR] = libs_root(project, env) or "${%s}" % VAR
        new = _VARIABLE.sub(lambda m: known.get(m.group(1), m.group(0)), text)
        if new == text:
            break
        text = new
    return text


def main(argv):
    if argv[:1] in (["-h"], ["--help"]):
        print(__doc__)
        return 0
    ok = (len(argv) == 2 and argv[0] == "libs-dir") or \
        (len(argv) == 3 and argv[0] == "repo-dir" and re.fullmatch(r"[a-z][a-z0-9-]*", argv[1]))
    if not ok:
        print("consumes.py: error input.invalid: usage: consumes.py libs-dir PATH | repo-dir NAME PATH\n"
              "  hint: the usage is in consumes.py --help\n  fix: consumes.py --help", file=sys.stderr)
        return 2
    try:
        d = libs_dir(argv[1]) if argv[0] == "libs-dir" else repo_dir(argv[1], argv[2])
    except clikit.CliError as e:
        return clikit.report("consumes.py", e)
    if d:
        print(d)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
