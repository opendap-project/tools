"""odw clikit: the command-line behaviour every odw tool shares (command standard §5, §6).

- `CliError(code, message, hint, fix, status=1)`: an error an agent can act on: a stable dotted code, a hint and
  a fix (a command to run).
- `report(tool, error, as_json)`: prints it on stderr as text and, with --json, as an `opendap.error/v1` document
  on stdout; returns its exit status.
- `Parser`: argparse whose `--help` starts `<front> <tool>: <summary>` and ends with examples, and whose usage
  errors (an unknown flag, a bad argument, an unknown subcommand) are `CliError("input.invalid", status=2)`.
- `summary(name, tools_toml=None)`: the tool's summary from a `tools.toml` (the domain folders' by default), the one
  source of that first line. The module loads on Python 3.9 (KiCad's); `summary` needs 3.11 (tomllib).
- `load_toml(path, code, shown, fix, status)`: a TOML file's contents; a file that does not parse is `CliError(code)` with
  its file and line (`error.file`, `error.line` in the JSON document), never a traceback.
- `main(tool, body, argv)`: runs `body(argv)` and turns `--help` into 0 and a `CliError` into its report.
- `workspace_root(start)`: the workspace (the nearest folder holding a workspace manifest, manifest.toml, or else a
  repos.tsv, that this user owns; ODAP_WORKSPACE_DIR overrides), read-only; `odw.workspace.root` is this function.

Shell tools use the same contract through `lib/cli.sh`. Spec: docs/specs/cli-conformance.md (Shared helper).
"""
import argparse
import functools
import json
import os
import pathlib
import stat
import sys

ERROR_SCHEMA = "opendap.error/v1"
# The tools.toml files that declare odw's tools: installed, they ship inside the package (odw/tools/<domain>.toml);
# in a checkout they are the domain folders' own, below the tools root (HL-71).
_HERE = pathlib.Path(__file__).resolve().parent


def _tools_tomls():
    if (_HERE / "tools").is_dir():
        return sorted((_HERE / "tools").glob("*.toml"))
    root = next((p for p in _HERE.parents if (p / "pyproject.toml").is_file()), _HERE.parent)
    return sorted(root.glob("*/tools.toml"))


@functools.lru_cache(maxsize=None)
def summary(name, tools_toml=None):
    """The summary a tools.toml (the domain folders' by default) declares for tool `name`: the one source of the --help
    first line. tomllib is imported here, so the module itself loads on Python 3.9 (KiCad's); there, without tomllib,
    the entry's `name` and `summary` lines are read as written (one basic string each)."""
    files = [pathlib.Path(tools_toml)] if tools_toml else _tools_tomls()
    try:
        import tomllib
    except ImportError:  # Python 3.9 / 3.10: the tools that must run there (odw init) still get their first line
        return next((s for f in files if f.is_file() for n, s in _entries(f.read_text()) if n == name), None)
    tools = [t for f in files if f.is_file() for t in tomllib.loads(f.read_text()).get("tool", [])]
    return next((t["summary"] for t in tools if t["name"] == name), None)


def _entries(text):
    """(name, summary) of each [[tool]] of a tools.toml, from its `name = "…"` and `summary = "…"` lines."""
    import re
    out, name = [], None
    for line in text.splitlines():
        m = re.match(r'\s*(name|summary)\s*=\s*"((?:[^"\\]|\\.)*)"', line)
        if line.strip() == "[[tool]]":
            name = None
        elif m and m[1] == "name":
            name = m[2]
        elif m and name is not None:
            out.append((name, m[2].replace('\\"', '"')))
            name = None
    return out


class CliError(Exception):
    def __init__(self, code, message, hint, fix, status=1, details=None):
        super().__init__(message)
        self.code, self.message, self.hint, self.fix, self.status = code, message, hint, fix, status
        self.details = details or {}


def load_toml(path, code, shown=None, fix=None, status=1):
    """The parsed TOML file at `path`. A file that does not parse is `CliError(code)` naming `shown` (the path as
    the user knows it), its line and column, with a hint on quoting and a fix (`fix`, else open the file)."""
    import re
    import shlex
    import tomllib
    path = pathlib.Path(path)
    shown = shown or str(path)
    try:
        return tomllib.loads(path.read_text())
    except tomllib.TOMLDecodeError as e:
        m = re.search(r"\(at line (\d+), column (\d+)\)", str(e))
        line, col = (int(m[1]), int(m[2])) if m else (getattr(e, "lineno", None), getattr(e, "colno", None))
        what = re.sub(r"\s*\(at (line \d+, column \d+|end of document)\)", "", getattr(e, "msg", str(e)))
        where = f"{shown}:{line}:{col}" if line else shown
        raise CliError(code, f"{where}: not valid TOML: {what}",
                       "a basic string escapes its quotes and backslashes (\\\", \\\\) or is a literal string ('...')",
                       fix or f"$EDITOR {shlex.quote(str(path))}", status, details={"file": shown, "line": line, "column": col}) from None


def report(tool, e, as_json=False):
    print(f"{tool}: error {e.code}: {e.message}\n  hint: {e.hint}\n  fix: {e.fix}", file=sys.stderr)
    if as_json:
        print(json.dumps({"schema": ERROR_SCHEMA, "ok": False, "error": {
            "code": e.code, "message": e.message, "hint": e.hint, "fix": [{"command": e.fix}], **e.details}}, ensure_ascii=False))
    return e.status


def owned(path):
    """True when `path` itself (never a symlink's target) belongs to this user."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return not stat.S_ISLNK(st.st_mode) and st.st_uid == os.getuid()


def workspace_root(start=None):
    """The nearest folder at or above `start` (default: the current folder) that holds the workspace manifest
    (manifest.toml with schema opendap.workspace-manifest/v1) or, where there is none, a repos.tsv, when this user
    owns the folder and the list; else None. ODAP_WORKSPACE_DIR overrides the search."""
    from odw import manifest  # standard library only; loads on Python 3.9
    env = os.environ.get("ODAP_WORKSPACE_DIR")
    if env:
        return pathlib.Path(env)
    d = pathlib.Path(start or os.getcwd()).resolve()
    for p in (d, *d.parents):
        for f in (p / manifest.NAME, p / manifest.LEGACY):
            if f.name == manifest.NAME and not manifest.is_workspace_manifest(f) or not f.is_file():
                continue
            return p if owned(p) and owned(f) else None  # the folder and the list, never a link
    return None


def no_workspace(tool):
    return CliError("workspace.not_found", "not inside a workspace (no manifest.toml here or above)",
                    "run it inside a workspace checkout, or name one", f"{tool} --workspace DIR", status=2)


class Parser(argparse.ArgumentParser):
    def __init__(self, *args, summary=None, examples=(), **kwargs):
        if examples:
            kwargs.setdefault("formatter_class", argparse.RawDescriptionHelpFormatter)
        super().__init__(*args, **kwargs)
        self.summary, self.examples = summary, list(examples)

    def error(self, message):
        top = self.prog.split(" ")[:2]
        raise CliError("input.invalid", message, f"the usage is in {' '.join(top)} --help",
                       f"{self.prog} --help", status=2)

    def format_help(self):
        text = super().format_help()
        if self.summary:
            text = f"{self.prog}: {self.summary}\n\n{text}"
        if self.examples:
            text += "\nExamples:\n" + "".join(f"  {x}\n" for x in self.examples)
        return text


def main(tool, body, argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    try:
        return body(argv)
    except SystemExit as e:
        return 0 if not e.code else 2 if e.code is True or isinstance(e.code, str) else e.code
    except CliError as e:
        return report(tool, e, "--json" in argv)
