#!/usr/bin/env python3
"""odw library: generate the KiCad library's symbols, footprints and 3D model data from a consumer's generator data.

The generators read only the two folders the command names: the data folder (--data: parts/, bga/, lands/,
tails/, envelopes.toml) and the library root the outputs are relative to (--out: symbols/,
footprints/, generator/models/, generator/bga/). libs runs them through the shared hooks kigen-current,
bga-current, generic-current and fpctail-current at the tools release it pins.
"""
from __future__ import annotations

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
GENERATORS = ("kigen", "bga", "generic", "fpctail")
FREECADCMD = "/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd"

USAGE = """usage: odw library <kigen|bga|generic|fpctail> --data DIR --out DIR [--check] [FILE.toml ...]
       odw library kigen --data DIR --out DIR [--check] --manifest FILE
       odw library test --data DIR --out DIR [SUITE ...]
       odw library models --out DIR

kigen, bga, generic and fpctail write their part of the library under --out from the data under --data; --check
writes nothing and exits 1 naming each file that is not what the data gives; kigen --check also checks the data that
needs no KiCad (pin tables against their part, the [part] lifecycle and second-source records, the part records of
records/ for parts without generator data). FILE.toml limits
kigen, bga or fpctail to those parts. --manifest FILE (kigen) first checks that file for product content (BOM lines,
product ADRs, the T1's use of a part) and exits 1 naming each line. test runs the generator test suites
(test_library, test_symbols, test_footprints, test_bga, test_lands, test_symlib, test_fpctail, test_craftlimits;
KiCad 10 for the load and plot checks) on that data and library. models builds the STEP models from
generator/models/ and generator/bga/ under --out with FreeCAD ($FREECADCMD, default """ + FREECADCMD + """).

Example: odw library kigen --data kicad/generator --out kicad --check
Exit status: 0 written or current, 1 stale or invalid data, 2 usage error."""

SUITES = ("test_library", "test_symbols", "test_footprints", "test_bga", "test_lands", "test_symlib", "test_fpctail",
          "test_craftlimits")


class Missing(ValueError):
    """A required folder argument that was not given: input.missing, naming the argument."""


def _usage_error(message, code="input.invalid"):
    print(f"odw library: error {code}: {message}\n  hint: {USAGE.splitlines()[0]}\n"
          "  fix: odw library --help", file=sys.stderr)
    return 2


def _take(args, flag):
    """The value after `flag` (removed from args), or None."""
    if flag not in args:
        return None
    i = args.index(flag)
    if i + 1 >= len(args) or args[i + 1].startswith("--"):
        raise ValueError(f"{flag} needs a value")
    value = args[i + 1]
    del args[i:i + 2]
    return value


def _folders(args, need_data=True):
    data, out = _take(args, "--data"), _take(args, "--out")
    if need_data and data is None:
        raise Missing("--data (the generator data folder: parts/, bga/, lands/, tails/, envelopes.toml); "
                      "nothing is guessed")
    if out is None:
        raise Missing("--out (the library root the outputs are relative to); nothing is guessed")
    if data is not None and not os.path.isdir(data):
        raise ValueError(f"--data {data}: no such folder")
    return data, out


def _generate(name, args):
    data, out = _folders(args)
    manifest = _take(args, "--manifest")
    if manifest is not None:
        if name != "kigen":
            raise ValueError("--manifest is a kigen option")
        if not os.path.isfile(manifest):
            raise ValueError(f"--manifest {manifest}: no such file")
        import productcontent
        found = productcontent.findings(manifest)
        for line in found:
            print(f"odw library: {line}", file=sys.stderr)
        if found:
            return 1
    import libconfig
    libconfig.configure(data, out)
    sys.path.insert(0, HERE)
    module = __import__(name)
    try:
        return module.main(args)
    except ValueError as e:  # malformed data (a land, an envelope, a part): exit 1, not a usage error
        print(f"odw library: error data.invalid: {e}", file=sys.stderr)
        return 1


def _test(args):
    data, out = _folders(args)
    suites = args or list(SUITES)
    unknown = [s for s in suites if s not in SUITES]
    if unknown:
        raise ValueError(f"unknown suite {unknown[0]} ({', '.join(SUITES)})")
    env = dict(os.environ, ODAP_LIBRARY_DATA=os.path.abspath(data), ODAP_LIBRARY_OUT=os.path.abspath(out))
    return subprocess.run([sys.executable, "-m", "unittest", *suites], cwd=os.path.join(HERE, "tests"),
                          env=env).returncode


def _models(args):
    _, out = _folders(args, need_data=False)
    cmd = os.environ.get("FREECADCMD", FREECADCMD)
    env = dict(os.environ, KIGEN_ROOT=os.path.abspath(out))
    for script in ("model.py", "bga_model.py"):
        rc = subprocess.run([cmd, os.path.join(HERE, script)], env=env).returncode
        if rc:
            return rc
    return 0


def main(argv):
    args = list(argv)
    if not args or args[0] in ("-h", "--help", "help"):
        print(USAGE)
        return 0 if args else 2
    cmd = args.pop(0)
    try:
        if cmd in GENERATORS:
            return _generate(cmd, args)
        if cmd == "test":
            return _test(args)
        if cmd == "models":
            return _models(args)
    except Missing as e:
        return _usage_error(str(e), "input.missing")
    except ValueError as e:
        return _usage_error(str(e))
    return _usage_error(f"unknown command {cmd} ({', '.join(GENERATORS)}, test, models)")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
