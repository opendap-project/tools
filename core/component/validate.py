"""odw component: validate a component's export/component.yaml against the export contract, and find the
export of a component another one consumes.

Usage:
    odw component validate [--json] [PATH...]
    odw component export [--json] REPOSITORY COMPONENT [--consumer DIR]

PATH is a component.yaml, an export/ folder, or a component repository (its export/component.yaml).
Default: the current folder.

Checks: the schema (schemas/component.schema.json, spec docs/specs/component-export.md); interface
names and file paths listed once; every listed file exists inside export/ (no links out of it);
files in export/ that are not listed are reported as warnings (README.md and component.yaml are
not exported files).

export prints the path of COMPONENT/export (COMPONENT a folder of REPOSITORY, "." for its root) at the
tag the consumer pins: DIR/component.toml's [consumes] REPOSITORY (DIR default: the current folder). The
checkout is the workspace's one copy of REPOSITORY at that tag (odw.workspace.pinned_checkout:
ODAP_<REPOSITORY>_DIR, else its workspace manifest row or the pinned worktree .state/pins/REPOSITORY@TAG); the
export must be valid and its version the pinned tag (rules 2 and 4). With --json: an
opendap.component-export/v1 document {path, version, files}.

Examples:
    odw component validate --json .
    odw component validate export/component.yaml
    odw component export t1 product --consumer emulator

Errors carry a stable dotted code, a hint and a fix (toolkit-host's odw.clikit; with --json, also an
opendap.error/v1 document on stdout).

Exit status: 0 valid, 1 invalid, 2 usage error.
"""
import json
import os
import sys

import jsonschema
import yaml

HERE = os.path.dirname(os.path.realpath(__file__))
SCHEMA = os.path.join(HERE, "..", "..", "schemas", "component.schema.json")  # the schemas domain (HL-71)
sys.path.insert(0, os.path.join(HERE, ".."))  # core/: clihost
from clihost import load, summary  # noqa: E402
from odw import workspace  # noqa: E402

TOOL = "odw component"
clikit = load(TOOL)
NOT_EXPORTED = {"component.yaml", "README.md", ".DS_Store"}


def locate(path):
    if os.path.isdir(path):
        for cand in (os.path.join(path, "component.yaml"), os.path.join(path, "export", "component.yaml")):
            if os.path.isfile(cand):
                return cand
        return os.path.join(path, "export", "component.yaml")
    return path


def validate(path, schema):
    errors, warnings = [], []
    if not os.path.isfile(path):
        return [f"{path}: not found"], warnings
    try:
        with open(path) as f:
            doc = yaml.safe_load(f)
    except yaml.YAMLError as e:
        return [f"{path}: not valid YAML: {e}"], warnings
    validator = jsonschema.Draft202012Validator(schema)
    for e in sorted(validator.iter_errors(doc), key=lambda e: list(e.absolute_path)):
        where = "/".join(str(p) for p in e.absolute_path) or "(top level)"
        errors.append(f"{where}: {e.message}")
    if errors or not isinstance(doc, dict):
        return errors, warnings
    names = [i["name"] for i in doc["interfaces"]]
    for n in sorted({n for n in names if names.count(n) > 1}):
        errors.append(f"interfaces: {n} is listed more than once")
    export = os.path.dirname(os.path.abspath(path))
    listed = [f["path"] for f in doc["files"]]
    for p in sorted({p for p in listed if listed.count(p) > 1}):
        errors.append(f"files: {p} is listed more than once")
    for p in listed:
        full = os.path.join(export, p)
        if os.path.basename(p) in NOT_EXPORTED and os.path.dirname(p) == "":
            errors.append(f"files: {p} is not an exported file")
        elif not os.path.realpath(full).startswith(os.path.realpath(export) + os.sep):
            errors.append(f"files: {p} resolves outside export/")
        elif not os.path.isfile(full):
            errors.append(f"files: {p} does not exist in export/")
    present = []
    for root, dirs, files in os.walk(export):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for f in files:
            rel = os.path.relpath(os.path.join(root, f), export)
            if rel not in NOT_EXPORTED:
                present.append(rel)
    for rel in sorted(set(present) - set(listed)):
        warnings.append(f"{rel} is in export/ but not listed in files")
    return errors, warnings


def export(repository, component, consumer):
    """(export folder, component.yaml document) of `component` in `repository` at the tag `consumer` pins."""
    pins = workspace.consumed(os.path.join(consumer, "component.toml"))
    if repository not in pins:
        raise clikit.CliError("component.not_pinned", f"{consumer}/component.toml pins no {repository} tag",
                              "a consumer reads another repository's export at the tag it records (rule 2)",
                              f'add {repository} = "<tag>" under [consumes] in {consumer}/component.toml', status=2)
    tag = pins[repository]
    checkout = workspace.pinned_checkout(repository, tag, start=consumer)
    folder = os.path.realpath(os.path.join(checkout, component, "export"))
    if not folder.startswith(os.path.realpath(checkout) + os.sep):
        raise clikit.CliError("input.invalid", f"{component} is not a folder of {repository}",
                              "COMPONENT is a path inside the repository", f"{TOOL} --help", status=2)
    with open(SCHEMA) as f:
        errors, _ = validate(os.path.join(folder, "component.yaml"), json.load(f))
    if errors:
        raise clikit.CliError("component.export_invalid", f"{repository} {tag} {component}/export: {errors[0]}",
                              "the producer's export does not meet the contract at this tag",
                              f"{TOOL} validate {folder}", details={"errors": errors})
    with open(os.path.join(folder, "component.yaml")) as f:
        doc = yaml.safe_load(f)
    if doc["version"] != tag:
        raise clikit.CliError("component.version_mismatch",
                              f"{repository} {tag} {component}/export says version {doc['version']}",
                              "an export is committed with the tag it names (rules 2 and 4)",
                              f"pin the tag the export names, or ask {repository} to regenerate its export")
    return folder, doc


def main(argv):
    if argv and argv[0] in ("-h", "--help", "help"):
        print(f"{TOOL}: {summary(clikit, 'component')}\n\n" + __doc__.split("\n", 1)[1].strip())
        return 0
    as_json = "--json" in argv

    def usage(message):
        return clikit.report(TOOL, clikit.CliError("input.invalid", message, "usage: odw component validate "
                                                   "[--json] [PATH...]", f"{TOOL} --help", status=2), as_json)
    if argv and argv[0] == "export":
        return export_main([a for a in argv[1:] if a != "--json"], as_json)
    if not argv or argv[0] != "validate":
        return usage(f"unknown command {argv[0]}" if argv else "no command (validate, export)")
    args = argv[1:]
    paths = [a for a in args if a != "--json"]
    flags = [p for p in paths if p.startswith("-")]
    if flags:
        return usage(f"unknown flag {flags[0]}")
    with open(SCHEMA) as f:
        schema = json.load(f)
    items = []
    for p in paths or ["."]:
        target = locate(p)
        errors, warnings = validate(target, schema)
        items.append({"path": target, "valid": not errors, "errors": errors, "warnings": warnings})
    ok = all(i["valid"] for i in items)
    if as_json:
        print(json.dumps({"schema": "opendap.component-validate/v1", "ok": ok, "items": items}, indent=2))
    else:
        for i in items:
            print(f"{'valid' if i['valid'] else 'INVALID'}  {os.path.relpath(i['path'])}")
            for e in i["errors"]:
                print(f"  error: {e}")
            for w in i["warnings"]:
                print(f"  warning: {w}")
    return 0 if ok else 1


def export_main(args, as_json):
    consumer = "."
    if "--consumer" in args:
        i = args.index("--consumer")
        if i + 1 >= len(args):
            args = ["-"]
        else:
            consumer, args = args[i + 1], args[:i] + args[i + 2:]
    if len(args) != 2 or any(a.startswith("-") for a in args):
        return clikit.report(TOOL, clikit.CliError(
            "input.invalid", "usage: odw component export [--json] REPOSITORY COMPONENT [--consumer DIR]",
            "REPOSITORY as in the workspace manifest; COMPONENT a folder of it", f"{TOOL} --help", status=2), as_json)
    try:
        folder, doc = export(args[0], args[1], os.path.abspath(consumer))
    except clikit.CliError as e:
        return clikit.report(TOOL, e, as_json)
    if as_json:
        print(json.dumps({"schema": "opendap.component-export/v1", "ok": True, "path": folder,
                          "version": doc["version"], "files": doc["files"]}, indent=2))
    else:
        print(folder)
    return 0
