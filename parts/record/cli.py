"""odw parts manifest: the part record, opendap.part/v1 (libs parts/manifest.toml).

Usage:
    odw parts manifest check [MANIFEST...] [--json]
    odw parts manifest ids MANIFEST [--write | --check]

check   validates each manifest against opendap.part/v1 (schemas/part.schema.json) and finds ids used twice;
        prints every error, or with --json one opendap.check-result/v1 document (one result per manifest).
        With no file it reads ./parts/manifest.toml (the libs repository root, where the pre-commit hook runs).
ids     gives every [[file]] without an id its id, <manufacturer key>/<MPN key>/<kind>, with -2, -3 ... for
        further files of the same part and kind, and adds schema = "opendap.part/v1" when it is missing; it
        changes no other line and never an id already written. Prints the result, or rewrites the file with
        --write; --check writes nothing and fails when an id or the schema key is missing.

Exit status: 0 valid (or written), 1 invalid or ids missing, 2 usage or unreadable file.
"""
import datetime
import json
import os
import sys
import tomllib

from record import manifest

TOOL = "odw parts"
DEFAULT = os.path.join("parts", "manifest.toml")


def _read(clikit, path):
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        return text, tomllib.loads(text)
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise clikit.CliError("manifest.unreadable", f"{path}: {e}", "a TOML manifest of external part files",
                              f"{TOOL} manifest check PATH/TO/manifest.toml", 2)


def cmd_check(clikit, args):
    as_json = "--json" in args
    paths = [a for a in args if a != "--json"]
    if any(p.startswith("-") for p in paths):
        raise clikit.CliError("input.invalid", f"unknown flag {[p for p in paths if p.startswith('-')][0]}",
                              "the usage is in odw parts manifest --help", f"{TOOL} manifest --help", 2)
    results, bad = [], False
    for path in paths or [DEFAULT]:
        errs = manifest.errors(_read(clikit, path)[1])
        bad = bad or bool(errs)
        for e in errs:
            if not as_json:
                print(f"{path}: {e}", file=sys.stderr)
        results.append({"id": f"part-record:{path}", "verdict": "fail" if errs else "pass",
                        "message": "; ".join(errs) if errs else f"valid {manifest.SCHEMA}"})
    if as_json:
        print(json.dumps({"schema": "opendap.check-result/v1", "tool": {"name": "odw parts manifest"},
                          "subject": {"repo": os.path.basename(os.getcwd())},
                          "generated": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                          "results": results}, indent=1))
    return 1 if bad else 0


def cmd_ids(clikit, args):
    write, check = "--write" in args, "--check" in args
    paths = [a for a in args if a not in ("--write", "--check")]
    if len(paths) != 1 or paths[0].startswith("-") or (write and check):
        raise clikit.CliError("input.invalid", "ids takes one MANIFEST and at most one of --write, --check",
                              "the usage is in odw parts manifest --help", f"{TOOL} manifest ids MANIFEST --write", 2)
    text, _ = _read(clikit, paths[0])
    try:
        new = manifest.assign_ids(text)
    except (ValueError, KeyError) as e:
        raise clikit.CliError("manifest.invalid", f"{paths[0]}: {e}", "every [[file]] names mpn, manufacturer and kind",
                              f"{TOOL} manifest check {paths[0]}", 2)
    if check:
        if new != text:
            print(f"{paths[0]}: ids or the schema key missing; fix: {TOOL} manifest ids {paths[0]} --write",
                  file=sys.stderr)
            return 1
        return 0
    if write:
        if new != text:
            with open(paths[0], "w", encoding="utf-8") as fh:
                fh.write(new)
        print(f"{TOOL}: {paths[0]}: ids current", file=sys.stderr)
        return 0
    sys.stdout.write(new)
    return 0


def main(clikit, argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__.strip())
        return 0 if argv else 2
    cmd, args = argv[0], list(argv[1:])
    try:
        if cmd == "check":
            return cmd_check(clikit, args)
        if cmd == "ids":
            return cmd_ids(clikit, args)
        raise clikit.CliError("input.invalid", f"unknown manifest command {cmd}",
                              "the usage is in odw parts manifest --help", f"{TOOL} manifest --help", 2)
    except clikit.CliError as e:
        return clikit.report(TOOL, e)
