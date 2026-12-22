"""odw crates: a Rust crate's folder is its name (RFC 0022).

Usage: odw crates check [PATH] [--json]

Reads every tracked Cargo.toml of the git repository that holds PATH (default: the current folder). Each Cargo
workspace declares its crate prefix in `[workspace.metadata.opendap] crate-prefix`; a member whose folder is `<path>`
relative to the workspace root is named `<prefix>-<path, each / as ->`, and the crate at the root itself `<prefix>`.
Fails: a workspace without a prefix, a member whose folder and name disagree (the result names the folder the name
implies), a `crates/` folder level, and a package outside every workspace. --json prints opendap.check-result/v1.
Exit status: 0 every crate in place, 1 a check failed, 2 usage (not a git repository). Spec: docs/specs/crates.md.
"""
import datetime as dt
import json
import pathlib
import subprocess
import sys
import tomllib

from odw import clikit

TOOL = "odw crates"
SCHEMA = "opendap.check-result/v1"
KIND_LEVELS = {"crates", "packages", "libs"}
SKIP = ("tests/fixtures/", "/tests/fixtures/")


def tracked_manifests(top):
    """Tracked Cargo.toml files of the repository at `top` (POSIX paths relative to it), fixtures excluded."""
    env = {k: v for k, v in __import__("os").environ.items() if not k.startswith("GIT_")}
    out = subprocess.run(["git", "-C", str(top), "ls-files", "-z", "--", "Cargo.toml", "*/Cargo.toml"],
                         capture_output=True, text=True, check=True, env=env, stdin=subprocess.DEVNULL).stdout
    return sorted(f for f in out.split("\0") if f and not any(s in f or f.startswith(s.lstrip("/")) for s in SKIP))


def expected_name(prefix, rel):
    """The name RFC 0022 gives the crate whose folder is `rel` (POSIX, relative to its workspace root; "" the root)."""
    return prefix if rel in ("", ".") else f"{prefix}-{rel.replace('/', '-')}"


def implied_folder(prefix, name):
    """The folder a crate named `name` belongs in, relative to its workspace root; None when the prefix differs."""
    if name == prefix:
        return ""
    if not name.startswith(prefix + "-"):
        return None
    return name[len(prefix) + 1:].replace("-", "/")


def _load(top, f):
    try:
        return tomllib.loads((pathlib.Path(top) / f).read_text())
    except (OSError, tomllib.TOMLDecodeError) as e:
        return {"__error__": str(e)}


def check(top):
    """[(id, verdict, message, path)] for the repository at `top`."""
    top = pathlib.Path(top)
    manifests = {f: _load(top, f) for f in tracked_manifests(top)}
    results = []
    workspaces = {}
    for f, doc in manifests.items():
        if "__error__" in doc:
            results.append((f"crates.unreadable:{f}", "fail", f"{f} does not parse: {doc['__error__']}", f))
            continue
        if "workspace" in doc:
            folder = str(pathlib.PurePosixPath(f).parent)
            folder = "" if folder == "." else folder
            prefix = doc["workspace"].get("metadata", {}).get("opendap", {}).get("crate-prefix")
            workspaces[folder] = prefix
            if not prefix:
                results.append((f"crates.no-prefix:{f}", "fail",
                                f"{f}: the Cargo workspace declares no [workspace.metadata.opendap] crate-prefix", f))
    for f, doc in manifests.items():
        name = doc.get("package", {}).get("name") if "__error__" not in doc else None
        if not name:
            continue
        folder = str(pathlib.PurePosixPath(f).parent)
        folder = "" if folder == "." else folder
        if KIND_LEVELS & set(folder.split("/")):
            results.append((f"crates.kind-level:{f}", "fail",
                            f"{name} sits under a kind folder ({folder}): a context's crates are its folders, "
                            "never in crates/, packages/ or libs/", f))
        owners = [w for w in workspaces if w == "" or folder == w or folder.startswith(w + "/")]
        if not owners:
            results.append((f"crates.no-workspace:{f}", "fail", f"{name} ({folder or '.'}) is in no Cargo workspace", f))
            continue
        ws = max(owners, key=len)
        prefix = workspaces[ws]
        if not prefix:
            continue
        rel = folder[len(ws):].lstrip("/") if ws else folder
        want = expected_name(prefix, rel)
        if name == want:
            results.append((f"crates.in-place:{f}", "pass", f"{name} is at {folder or '.'}", f))
            continue
        where = implied_folder(prefix, name)
        hint = (f"its name puts it at {('/'.join(p for p in (ws, where) if p)) or '.'}" if where is not None
                else f"its name does not start with the workspace's prefix {prefix!r}")
        results.append((f"crates.off-folder:{f}", "fail",
                        f"{name} is at {folder or '.'}, whose name would be {want}; {hint}", f))
    return results


def document(top, results):
    return {"schema": SCHEMA, "tool": {"name": f"{TOOL} check"}, "subject": {"repo": pathlib.Path(top).name},
            "generated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "results": [{"id": i, "rule": i.split(":")[0], "verdict": v, "message": m, "location": {"path": p}}
                        for i, v, m, p in results]}


def _top(path):
    env = {k: v for k, v in __import__("os").environ.items() if not k.startswith("GIT_")}
    r = subprocess.run(["git", "-C", str(path), "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                       env=env, stdin=subprocess.DEVNULL)
    return pathlib.Path(r.stdout.strip()) if r.returncode == 0 else None


def main(argv=None):
    return clikit.main(TOOL, _main, argv)


def _main(argv):
    ap = clikit.Parser(prog=TOOL, summary=clikit.summary("crates"),
                       description="A Rust crate's folder is its name (RFC 0022).",
                       examples=["odw crates check", "odw crates check public/host --json"])
    sub = ap.add_subparsers(dest="cmd", required=True, parser_class=clikit.Parser)
    ck = sub.add_parser("check", help="check every tracked Cargo.toml of a repository")
    ck.add_argument("path", nargs="?", default=".")
    ck.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    top = _top(args.path)
    if top is None:
        raise clikit.CliError("crates.not-a-repository", f"{args.path} is not in a git repository",
                              "odw crates check reads a repository's tracked Cargo.toml files",
                              "odw crates check PATH-IN-A-REPOSITORY")
    results = check(top)
    failed = [r for r in results if r[1] == "fail"]
    if args.json:
        print(json.dumps(document(top, results), indent=2))
    else:
        for i, v, m, _ in results:
            if v != "pass":
                print(f"{v} {m}")
        n = sum(1 for r in results if r[1] == "pass")
        print(f"{TOOL}: {n} crates in place, {len(failed)} failures", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
