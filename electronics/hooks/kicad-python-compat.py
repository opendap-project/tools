#!/usr/bin/env python3
"""kicad-python-compat: the Python that KiCad's own interpreter runs stays within that interpreter's version.

Usage:
    kicad-python-compat.py [FILE...]

The engine of the kicad-python-compat pre-commit hook (.pre-commit-hooks.yaml), run from the repository's root. KiCad
bundles its own Python (3.9 in KiCad 10), older than the host's, and a script that imports pcbnew runs under it. The
hook takes the closure of such code: every tracked .py file that imports pcbnew, and every module of the repository
it imports, at any depth (a name resolves against the importing file's folder and each folder above it, up to the
root, so a package imported by its name is found). Files that only the host runs (a build script that starts KiCad's
Python as a separate process) are outside the closure. With FILE arguments the hook checks only when one of them is
in the closure; with none it checks the whole closure.

On the closure it refuses:
- a 3.11-only standard module (tomllib) imported when the module loads, outside a try that catches ImportError
  (read TOML lazily, or fall back to the tomli that KiCad ships);
- an X | Y annotation evaluated at run time (a function's parameters and return, a module or class variable)
  without `from __future__ import annotations`;
- any file KiCad's Python cannot compile (3.10+ syntax such as match), checked by that interpreter itself.

KiCad's Python is $KICAD_PY, else KiCad.app's ($KICAD_APP, default /Applications/KiCad/KiCad.app; the locator of
core/kicad/kicadcli.py). Without it the compile step is skipped with a note on stderr and the source checks still
run. Each finding is printed as `path:line: message`. Python 3.9 or later, standard library only.

Exit status: 0 no finding, 1 a finding, 2 usage error.
"""
import ast
import os
import subprocess
import sys

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "core", "kicad"))
import kicadcli  # noqa: E402  the one KiCad locator (HL-11)

TOOL = "kicad-python-compat"
NEWER_STDLIB = {"tomllib": "3.11"}  # standard modules KiCad's Python does not have
IMPORT_ERRORS = {"ImportError", "ModuleNotFoundError", "Exception", "BaseException"}
COMPILE = """import sys
bad = 0
for p in sys.argv[sys.argv.index("--") + 1:]:
    try:
        compile(open(p, "rb").read(), p, "exec")
    except SyntaxError as e:
        bad = 1
        print(f"{p}:{e.lineno or 1}: {e.msg} (KiCad's Python {sys.version_info[0]}.{sys.version_info[1]})")
sys.exit(bad)
"""


def kicad_python():
    """KiCad's Python, or None."""
    p = os.environ.get("KICAD_PY") or os.path.join(kicadcli.app(), "Contents", "Frameworks", "Python.framework",
                                                    "Versions", "Current", "bin", "python3")
    return p if os.path.isfile(p) and os.access(p, os.X_OK) else None


def tracked_python():
    """The repository's tracked .py files, relative to the root (the working directory)."""
    r = subprocess.run(["git", "ls-files", "-z", "--", "*.py"], capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"{TOOL}: not a git repository: {r.stderr.strip()}")
    return sorted(p for p in r.stdout.split("\0") if p and os.path.isfile(p))


def parse(path):
    try:
        with open(path, "rb") as f:
            return ast.parse(f.read(), path)
    except (SyntaxError, ValueError):
        return None  # the compile step reports it


def imported(tree):
    """(module name, names, level) of every import in the tree, at any depth."""
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                yield a.name, [], 0
        elif isinstance(n, ast.ImportFrom):
            yield n.module or "", [a.name for a in n.names], n.level


def resolve(importer, module, names, level, files):
    """The repository files an import of `importer` loads."""
    here = os.path.dirname(importer)
    if level:
        for _ in range(level - 1):
            here = os.path.dirname(here)
        bases = [here]
    else:
        bases, d = [], here
        while True:
            bases.append(d)
            if not d:
                break
            d = os.path.dirname(d)
    out = set()
    parts = [p for p in module.split(".") if p]
    for base in bases:
        stem = os.path.join(base, *parts) if parts else base
        found = [c for c in (stem + ".py", os.path.join(stem, "__init__.py")) if parts and c in files]
        found += [c for n in names for c in (os.path.join(stem, n + ".py"), os.path.join(stem, n, "__init__.py"))
                  if c in files]
        if found:
            out.update(found)
            break
    return out


def closure(files, trees):
    """Every file reached from a file that imports pcbnew."""
    fileset = set(files)
    todo = [f for f in files if trees.get(f) and any(m.split(".")[0] == "pcbnew" for m, _, _ in imported(trees[f]))]
    seen = set(todo)
    while todo:
        f = todo.pop()
        for m, names, level in imported(trees[f]) if trees.get(f) else ():
            for g in resolve(f, m, names, level, fileset) - seen:
                seen.add(g)
                todo.append(g)
    return sorted(seen)


def guarded(stack):
    """True when an enclosing try catches ImportError."""
    for n in stack:
        if isinstance(n, ast.Try):
            for h in n.handlers:
                kinds = h.type.elts if isinstance(h.type, ast.Tuple) else [h.type]
                if h.type is None or any(isinstance(k, ast.Name) and k.id in IMPORT_ERRORS for k in kinds):
                    return True
    return False


def load_time_imports(tree):
    """(node, enclosing nodes) of the imports that run when the module loads: not inside a function."""
    def walk(node, stack):
        for c in ast.iter_child_nodes(node):
            if isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                continue
            if isinstance(c, (ast.Import, ast.ImportFrom)):
                yield c, stack
            yield from walk(c, stack + [c])
    yield from walk(tree, [])


def has_union(ann):
    return ann is not None and any(isinstance(n, ast.BinOp) and isinstance(n.op, ast.BitOr) for n in ast.walk(ann))


def runtime_annotations(tree):
    """Annotations evaluated at run time: function parameters and returns, module and class variables."""
    def walk(node, in_function):
        for c in ast.iter_child_nodes(node):
            if isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef)):
                a = c.args
                for arg in a.posonlyargs + a.args + a.kwonlyargs + [a.vararg, a.kwarg]:
                    if arg is not None:
                        yield arg.annotation
                yield c.returns
                yield from walk(c, True)
            elif isinstance(c, ast.AnnAssign) and not in_function:
                yield c.annotation
            elif isinstance(c, ast.ClassDef):
                yield from walk(c, False)
            else:
                yield from walk(c, in_function)
    yield from walk(tree, False)


def source_findings(path, tree):
    out = []
    for node, stack in load_time_imports(tree):
        mods = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
        for m in mods:
            top = m.split(".")[0]
            if top in NEWER_STDLIB and not guarded(stack):
                out.append(f"{path}:{node.lineno}: {top} (Python {NEWER_STDLIB[top]}) imported when the module loads;"
                           f" KiCad's Python does not have it: import it lazily or fall back to tomli")
    postponed = any(isinstance(n, ast.ImportFrom) and n.module == "__future__" and
                    any(a.name == "annotations" for a in n.names) for n in tree.body)
    if not postponed:
        for ann in runtime_annotations(tree):
            if has_union(ann):
                out.append(f"{path}:{ann.lineno}: X | Y annotation evaluated at run time (Python 3.10);"
                           f" use Optional/Union or `from __future__ import annotations`")
    return out


def main(argv):
    if any(a.startswith("-") for a in argv):
        print(__doc__, file=sys.stderr)
        return 2
    files = tracked_python()
    trees = {f: parse(f) for f in files}
    reach = closure(files, trees)
    if argv and not set(os.path.normpath(a) for a in argv) & set(reach):
        return 0
    findings = []
    for f in reach:
        if trees.get(f) is not None:
            findings += source_findings(f, trees[f])
    py = kicad_python()
    if py is None:
        print(f"{TOOL}: KiCad's Python not found (set KICAD_PY or install KiCad 10): compile step skipped",
              file=sys.stderr)
    elif reach:
        r = subprocess.run([py, "-I", "-c", COMPILE, "--", *reach], capture_output=True, text=True)
        findings += [line for line in r.stdout.splitlines() if line.strip()]
        if r.returncode not in (0, 1) or (r.returncode == 1 and not r.stdout.strip()):
            findings.append(f"{TOOL}: KiCad's Python failed: {r.stderr.strip()[:500]}")
    for line in findings:
        print(line)
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
