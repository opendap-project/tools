#!/usr/bin/env python3
"""The libs checkout a KiCad project reads: the tag its component pins (D-LIBS-PIN).

A component (a folder with a component.toml) pins the libs release it consumes:

    [consumes]
    libs = "v0.3.13"

Its KiCad projects reach libs through the path variable ${ODAP_LIBS_DIR} (library tables, 3D models) and its
rule manifests through `${ODAP_LIBS_DIR}/...` sources (odw dru compose). The workspace's one libs checkout is that
directory (odw.workspace.pinned_checkout): ODAP_LIBS_DIR when set, which must be at the pinned tag; else the libs
row of repos.tsv, read at the tag through <workspace>/.state/pins/libs@<tag> when that working copy has moved on. The electronics wrappers (odw dru, the kicad-erc and kicad-drc hooks,
fab-package.sh) set ODAP_LIBS_DIR from here before KiCad runs.

Usage:
    consumes.py libs-dir PATH    print the pinned libs checkout for the component that holds PATH; print
                                 nothing when no component.toml above PATH pins libs

Exit status: 0 found (or nothing pinned), 1 the checkout is not at the pinned tag, 2 usage error, no checkout
or an unknown tag.
"""
import os
import pathlib
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "core"))  # odw core

from odw import clikit, workspace  # noqa: E402

VAR = "ODAP_LIBS_DIR"


def component_toml(path):
    """The nearest component.toml at or above PATH (a file or a folder), or None."""
    p = pathlib.Path(path).resolve()
    for d in ([p] if p.is_dir() else []) + list(p.parents):
        if (d / "component.toml").is_file():
            return d / "component.toml"
    return None


def libs_dir(path):
    """The pinned libs checkout of the component that holds PATH, or None when it pins none.
    Raises clikit.CliError when the checkout is missing or not at the tag."""
    ct = component_toml(path)
    tag = workspace.consumed(ct).get("libs") if ct else None
    if not tag:
        return None
    return workspace.pinned_checkout("libs", tag, start=str(ct.parent))


def kicad_env(path, env=None):
    """ENV (default os.environ) with ODAP_LIBS_DIR set to the component's pinned libs checkout, when it pins one."""
    out = dict(os.environ if env is None else env)
    d = libs_dir(path)
    if d:
        out[VAR] = str(d)
    return out


def main(argv):
    if argv[:1] in (["-h"], ["--help"]):
        print(__doc__)
        return 0
    if len(argv) != 2 or argv[0] != "libs-dir":
        print("consumes.py: error input.invalid: usage: consumes.py libs-dir PATH\n"
              "  hint: the usage is in consumes.py --help\n  fix: consumes.py --help", file=sys.stderr)
        return 2
    try:
        d = libs_dir(argv[1])
    except clikit.CliError as e:
        return clikit.report("consumes.py", e)
    if d:
        print(d)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
