"""odw license: REUSE licensing of a repository, checked against the licensing policy as data.

Usage: odw license check [PATH] [--policy FILE] [--policy-only] [--json]
       odw license policy [--policy FILE] [--json]

The policy is `templates/licensing.toml` of the workspace (opendap.licensing/v1; --policy names another file): each
[[kind]] of content with its SPDX license and, optionally, the annotation paths that always hold that kind.
`check` runs `reuse lint` on PATH (default: the current folder; `$ODAP_REUSE`, else `reuse` on PATH) unless
--policy-only, then reads every REUSE.toml under PATH (tracked or not ignored; tests/fixtures/ skipped) and checks
each [[annotations]] entry: whose copyright is only the policy's holder (OpenDAP's own content) must carry a
license of the policy, all of an SPDX expression's licenses included, and each of its paths that matches a kind's
`paths` must carry that kind's license; an entry with another holder is third-party, reported and not checked.
--json prints opendap.check-result/v1. `policy` prints the policy as a Markdown table (--json: the data).
Exit status: 0 compliant, 1 a check failed, 2 usage (no policy, an invalid policy, no reuse).
Spec: docs/specs/license.md.
"""
import datetime as dt
import fnmatch
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tomllib

from odw import clikit

TOOL = "odw license"
SCHEMA = "opendap.check-result/v1"
POLICY_SCHEMA = "opendap.licensing/v1"
POLICY_PATH = ("templates", "licensing.toml")
SKIP = "tests/fixtures/"
FIX_POLICY = "odw license check --policy FILE, or run it inside a workspace checkout"


def _env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def load_policy(path):
    """The policy at `path`, checked: its schema, its holder and kinds that each name an id and a license."""
    doc = clikit.load_toml(path, "licensing.policy_invalid", status=2)

    def bad(why):
        raise clikit.CliError("licensing.policy_invalid", f"{path}: {why}",
                              "the policy format is in tools workspace/docs/specs/license.md",
                              f"fix {path}", 2)
    if doc.get("schema") != POLICY_SCHEMA:
        bad(f"schema is not {POLICY_SCHEMA}")
    if not isinstance(doc.get("copyright"), str) or not doc["copyright"]:
        bad("no copyright holder")
    kinds = doc.get("kind")
    if not isinstance(kinds, list) or not kinds:
        bad("no [[kind]]")
    for k in kinds:
        if not all(isinstance(k.get(f), str) and k[f] for f in ("id", "content", "spdx")):
            bad(f"kind {k.get('id', '?')} needs id, content and spdx")
        if not isinstance(k.get("paths", []), list):
            bad(f"kind {k['id']}: paths is a list")
    return doc


def find_policy(start):
    ws = clikit.workspace_root(start)
    path = ws.joinpath(*POLICY_PATH) if ws else None
    if path is None or not path.is_file():
        raise clikit.CliError("licensing.policy_not_found", "no licensing policy found",
                              "the policy is templates/licensing.toml of the workspace", FIX_POLICY, 2)
    return path


def reuse_files(top):
    """REUSE.toml files under `top` (POSIX, relative to it): git's tracked and not-ignored ones, else a walk."""
    r = subprocess.run(["git", "-C", str(top), "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--",
                        "REUSE.toml", "*/REUSE.toml"], capture_output=True, text=True, env=_env(),
                       stdin=subprocess.DEVNULL)
    if r.returncode == 0:
        found = set(f for f in r.stdout.split("\0") if f)
    else:
        found = {str(p.relative_to(top).as_posix()) for p in pathlib.Path(top).rglob("REUSE.toml")}
    return sorted(f for f in found if SKIP not in f)


def licenses(expr):
    """The license identifiers of an SPDX expression (operators, exceptions and parentheses left out)."""
    words = re.split(r"[\s()]+", expr or "")
    out, skip = [], False
    for w in words:
        if not w or w in ("AND", "OR"):
            continue
        if w == "WITH":
            skip = True
            continue
        if not skip:
            out.append(w.rstrip("+"))
        skip = False
    return out


def _own(holders, holder):
    holders = [holders] if isinstance(holders, str) else list(holders or [])
    return bool(holders) and all(holder in h for h in holders)


def _check_entry(policy, where, n, entry):
    allowed = {k["spdx"] for k in policy["kind"]}
    expr = entry.get("SPDX-License-Identifier", "")
    rid = f"{where}#{n}"
    paths = entry.get("path", [])
    paths = [paths] if isinstance(paths, str) else list(paths)
    if not _own(entry.get("SPDX-FileCopyrightText"), policy["copyright"]):
        return [(f"licensing.third-party:{rid}", "info", f"{', '.join(paths)}: third-party content under {expr}",
                 where)]
    out = [p for p in licenses(expr) if p not in allowed]
    if out:
        return [(f"licensing.not-in-policy:{rid}", "fail",
                 f"{', '.join(paths)}: {expr} is not in the licensing policy ({', '.join(out)})", where)]
    for k in policy["kind"]:
        for p in paths:
            if any(fnmatch.fnmatchcase(p, g) for g in k.get("paths", [])) and expr != k["spdx"]:
                return [(f"licensing.kind-mismatch:{rid}:{p}", "fail",
                         f"{p} holds {k['id']} ({k['content']}), licensed {k['spdx']}, not {expr}", where)]
    return [(f"licensing.in-policy:{rid}", "pass", f"{', '.join(paths)}: {expr}", where)]


def check_annotations(top, policy):
    """[(id, verdict, message, path)] for every [[annotations]] entry of the REUSE.toml files under `top`."""
    results = []
    for f in reuse_files(top):
        try:
            doc = tomllib.loads((pathlib.Path(top) / f).read_text())
        except (OSError, tomllib.TOMLDecodeError) as e:
            results.append((f"licensing.unreadable:{f}", "fail", f"{f} does not parse: {e}", f))
            continue
        for n, entry in enumerate(doc.get("annotations", []), 1):
            results.extend(_check_entry(policy, f, n, entry))
    return results


def lint(top):
    """`reuse lint` on `top` as one result."""
    exe = os.environ.get("ODAP_REUSE") or shutil.which("reuse")
    if not exe or not os.access(exe, os.X_OK):
        raise clikit.CliError("licensing.reuse_not_found", "reuse is not installed",
                              "the REUSE lint runs the reuse tool (env/Brewfile)",
                              "public/tools/env/setup.sh, or odw license check --policy-only", 2)
    r = subprocess.run([exe, "--root", str(top), "lint", "--json"], capture_output=True, text=True, env=_env(),
                       stdin=subprocess.DEVNULL)
    try:
        doc = json.loads(r.stdout)
    except json.JSONDecodeError:
        return ("licensing.reuse-lint", "error", f"reuse lint printed no JSON: {r.stderr.strip()[:300]}", ".")
    if doc.get("summary", {}).get("compliant"):
        return ("licensing.reuse-lint", "pass", "reuse lint: compliant", ".")
    found = [f"{k} ({len(v)})" for k, v in (doc.get("non_compliant") or {}).items() if v]
    return ("licensing.reuse-lint", "fail", f"reuse lint: not compliant: {', '.join(found) or 'see reuse lint'}", ".")


def document(top, results):
    return {"schema": SCHEMA, "tool": {"name": f"{TOOL} check"}, "subject": {"repo": pathlib.Path(top).name},
            "generated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "results": [{"id": i, "rule": i.split(":")[0], "verdict": v, "message": m, "location": {"path": p}}
                        for i, v, m, p in results]}


def table(policy):
    rows = ["| Content | SPDX identifier |", "|---|---|"]
    rows += [f"| {k['content']} | `{k['spdx']}` |" for k in policy["kind"]]
    return "\n".join(rows + ["", f"Copyright: \"{policy['copyright']}\". {policy.get('principle', '')}".rstrip()])


def main(argv=None):
    return clikit.main(TOOL, _main, argv)


def _parser():
    ap = clikit.Parser(prog=TOOL, summary=clikit.summary("license"),
                       description="REUSE licensing checked against the licensing policy (templates/licensing.toml).",
                       examples=["odw license check", "odw license check public/libs --json",
                                 "odw license policy"])
    sub = ap.add_subparsers(dest="cmd", required=True, parser_class=clikit.Parser)
    ck = sub.add_parser("check", help="reuse lint and every REUSE.toml annotation against the policy")
    ck.add_argument("path", nargs="?", default=".")
    ck.add_argument("--policy-only", action="store_true", help="skip reuse lint")
    po = sub.add_parser("policy", help="print the policy as a table (--json: the data)")
    for p in (ck, po):
        p.add_argument("--policy", help="the policy file (default: the workspace's templates/licensing.toml)")
        p.add_argument("--json", action="store_true")
    return ap


def _main(argv):
    args = _parser().parse_args(argv)
    start = getattr(args, "path", ".")
    if not pathlib.Path(start).is_dir():
        raise clikit.CliError("input.invalid", f"{start} is not a folder", "odw license check reads a repository",
                              "odw license check PATH-OF-A-REPOSITORY", 2)
    policy = load_policy(args.policy or find_policy(start))
    if args.cmd == "policy":
        print(json.dumps(policy, indent=2) if args.json else table(policy))
        return 0
    top = pathlib.Path(start).resolve()
    results = ([] if args.policy_only else [lint(top)]) + check_annotations(top, policy)
    failed = [r for r in results if r[1] in ("fail", "error")]
    if args.json:
        print(json.dumps(document(top, results), indent=2))
    else:
        for i, v, m, _ in results:
            if v not in ("pass", "info"):
                print(f"{v} {m}")
        print(f"{TOOL}: {len(results) - len(failed)} in order, {len(failed)} failures", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
