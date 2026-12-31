"""odw interface: check interface records (opendap.interface/v1, RFC 0018 §2), their profiles and their data.

An interface folder holds `interface.toml` and the files it names. `check` validates the record against
schemas/interface.schema.json; then, for each profile, that its file is a valid JSON Schema 2020-12 named after the
profile (`title` starts `<schema>:`, `properties.schema.const` is the name), that it refines the base its record
declares (`allOf` holds a `$ref` to `…/interface.schema.json#/$defs/data` or `#/$defs/declaration`) and closes itself
(`unevaluatedProperties: false`); then that every data file it lists parses, names the profile as its schema, is valid
against the profile (the base resolved from this root's schemas, nothing fetched) and, for a data profile, carries
the record's interface id and revision.

Spec: core/docs/specs/interface-records.md.
"""
import datetime
import json
import pathlib
import sys
import tomllib

import jsonschema

from odw import clikit, schemas

TOOL = "odw interface"
RECORD = "interface.toml"
BASE_ID = schemas.schema("interface")["$id"]


def _problem(code, path, message):
    return {"code": code, "path": str(path), "message": message}


def _load(path):
    try:
        if path.suffix == ".toml":
            return tomllib.loads(path.read_text()), None
        return json.loads(path.read_text()), None
    except (tomllib.TOMLDecodeError, json.JSONDecodeError, UnicodeDecodeError) as e:
        return None, f"does not parse: {e}"


def _refines(profile, base):
    """True when the profile's allOf holds a $ref to the interface schema's $defs/<base>."""
    want = f"{BASE_ID}#/$defs/{base}"
    return any(isinstance(x, dict) and x.get("$ref") == want for x in profile.get("allOf", []))


def _check_profile(folder, record, entry):
    out, name, path = [], entry["schema"], folder / entry["file"]
    if not path.is_file():
        return [_problem("interface.profile.missing", path, f"profile {name}: no file {entry['file']}")]
    profile, err = _load(path)
    if err or not isinstance(profile, dict):
        return [_problem("interface.profile.invalid", path, err or "not a JSON object")]
    try:
        jsonschema.Draft202012Validator.check_schema(profile)
    except jsonschema.SchemaError as e:
        return [_problem("interface.profile.invalid", path, f"not a valid JSON Schema 2020-12: {e.message}")]
    if not str(profile.get("title", "")).startswith(f"{name}:"):
        out.append(_problem("interface.profile.name", path, f"title does not start with '{name}:'"))
    if profile.get("properties", {}).get("schema", {}).get("const") != name:
        out.append(_problem("interface.profile.name", path, f"properties.schema.const is not '{name}'"))
    if not _refines(profile, entry["base"]):
        out.append(_problem("interface.profile.base", path,
                            f"allOf holds no $ref to {BASE_ID}#/$defs/{entry['base']}"))
    if profile.get("unevaluatedProperties") is not False:
        out.append(_problem("interface.profile.open", path, "unevaluatedProperties is not false"))
    if out:
        return out
    for rel in entry.get("data", []):
        out += _check_data(folder / rel, record, entry, profile)
    return out


def _check_data(path, record, entry, profile):
    if not path.is_file():
        return [_problem("interface.data.missing", path, f"profile {entry['schema']}: no file {path.name}")]
    doc, err = _load(path)
    if err:
        return [_problem("interface.data.invalid", path, err)]
    out = [_problem("interface.data.schema", path, e) for e in schemas.errors_against(doc, profile)]
    if isinstance(doc, dict) and doc.get("schema") != entry["schema"]:
        out.append(_problem("interface.data.schema", path, f"schema is not '{entry['schema']}'"))
    if entry["base"] == "data" and isinstance(doc, dict):
        for key, want in (("interface", record["id"]), ("revision", record["revision"])):
            if key in doc and doc[key] != want:
                out.append(_problem("interface.data.identity", path,
                                    f"{key} '{doc[key]}' is not the record's '{want}'"))
    return out


def check(folder):
    """Every problem of the interface in `folder` (a folder holding interface.toml), as dicts with code, path, message."""
    folder = pathlib.Path(folder)
    path = folder / RECORD
    if not path.is_file():
        return [_problem("interface.not_found", path, f"no {RECORD} in {folder}")]
    record, err = _load(path)
    if err:
        return [_problem("interface.record.invalid", path, err)]
    out = [_problem("interface.record.schema", path, e) for e in schemas.errors(record, "interface")]
    if out:
        return out
    if record["id"] != folder.resolve().name:
        out.append(_problem("interface.record.id", path, f"id '{record['id']}' is not the folder name '{folder.resolve().name}'"))
    for entry in record["profile"]:
        if entry["base"] == "declaration" and entry.get("data"):
            out.append(_problem("interface.record.schema", path,
                                f"profile {entry['schema']}: a declaration profile lists no data files"))
            continue
        out += _check_profile(folder, record, entry)
    return out


def _repo(folder):
    """The repository holding `folder`: its origin's name, else its top folder's name, else the folder's."""
    import subprocess
    git = ["git", "-C", str(folder)]
    url = subprocess.run([*git, "remote", "get-url", "origin"], capture_output=True, text=True).stdout.strip()
    if url:
        return url.rstrip("/").rsplit("/", 1)[-1].removesuffix(".git")
    top = subprocess.run([*git, "rev-parse", "--show-toplevel"], capture_output=True, text=True).stdout.strip()
    return pathlib.Path(top or folder).resolve().name


def _report(folders, problems):
    results = [{"id": str(f), "verdict": "pass" if not problems[f] else "fail",
                "message": "valid" if not problems[f] else f"{len(problems[f])} problem(s)"} for f in folders]
    results += [{"id": p["path"], "rule": p["code"], "verdict": "fail", "message": p["message"]}
                for f in folders for p in problems[f]]
    return {"schema": "opendap.check-result/v1", "tool": {"name": "odw interface"}, "subject": {"repo": _repo(folders[0]), "path": str(folders[0])},
            "generated": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "results": results}


def _parser():
    ap = clikit.Parser(prog=TOOL, summary=clikit.summary("interface"),
                       description="Interface records as data (RFC 0018): the record, its profiles and their data.",
                       epilog="exit status: 0 valid, 1 a problem found, 2 usage error",
                       examples=["odw interface check standard/interfaces/hat-v2",
                                 "odw interface check interfaces/faceplate interfaces/hat-mount --json"])
    sub = ap.add_subparsers(dest="cmd", required=True, parser_class=clikit.Parser)
    ck = sub.add_parser("check", help="validate each interface folder's record, profiles and data")
    ck.add_argument("folder", nargs="+", help="a folder holding interface.toml")
    ck.add_argument("--json", action="store_true", help="print an opendap.check-result/v1 document on stdout")
    return ap


def _main(argv):
    args = _parser().parse_args(argv)
    folders = [pathlib.Path(f) for f in args.folder]
    for f in folders:
        if not f.is_dir():
            raise clikit.CliError("input.invalid", f"{f} is not a folder", "FOLDER is an interface folder holding interface.toml",
                                  f"ls {f.parent}", status=2)
    problems = {f: check(f) for f in folders}
    for f in folders:
        for p in problems[f]:
            print(f"{TOOL}: error {p['code']}: {p['path']}: {p['message']}", file=sys.stderr)
    if args.json:
        print(json.dumps(_report(folders, problems), ensure_ascii=False))
    return 1 if any(problems.values()) else 0


def main(argv=None):
    return clikit.main(TOOL, _main, argv)


if __name__ == "__main__":
    sys.exit(main())
