"""A board plugin and what the engine hands it: the safe loader and the Api (plugin API 1).

The plugin is a Python module named by schematic.toml (`plugin`, relative to that file) that defines
`API = 1` and `build(proj, api)`. It is loaded from its file path only. Before it runs, CONFIG and the plugin
must be regular files inside the git toplevel of CONFIG's repository, and everything the import system can
load from the plugin's folder (import_paths: the folder, its package folders and __pycache__, every file with an
importable suffix, at any depth) must be this user's, not a link, and not writable by group or others. Modules
of the folder then load only from .py source, each read from the file descriptor that is checked against what
the check saw (Guard: device, inode, size, mtime), never from cached bytecode or a compiled module; its folder is
on sys.path only while it loads and builds, for its sibling imports, and its modules leave sys.modules after.
Spec: electronics/docs/specs/schematic-generator.md.
"""

from __future__ import annotations

import importlib.abc
import importlib.machinery
import importlib.util
import os
import stat
import subprocess
import sys

API = 1


class PluginError(Exception):
    """A refusal: code (input.invalid, plugin.unsafe, plugin.api, plugin.failed), message, hint, fix, status."""

    def __init__(self, code, message, hint, fix, status=2):
        super().__init__(message)
        self.code, self.message, self.hint, self.fix, self.status = code, message, hint, fix, status


def toplevel(path):
    """The git toplevel of the repository holding PATH (a folder), or None outside any."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}   # a hook's GIT_DIR names another repo
    r = subprocess.run(["git", "-C", path, "rev-parse", "--show-toplevel"], capture_output=True, text=True, env=env)
    return os.path.realpath(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else None


def owned(path, kind):
    """None when PATH is a `kind` ("file" or "dir") of this user and not a link, else why not."""
    try:
        st = os.lstat(path)
    except OSError:
        return "does not exist"
    if stat.S_ISLNK(st.st_mode):
        return "is a symbolic link"
    if not (stat.S_ISREG(st.st_mode) if kind == "file" else stat.S_ISDIR(st.st_mode)):
        return f"is not a {'regular file' if kind == 'file' else 'folder'}"
    if st.st_uid != os.getuid():
        return "belongs to another user"
    if st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        return "is writable by group or others"
    return None


SUFFIXES = tuple(importlib.machinery.all_suffixes())     # .py, .pyc and the extension-module suffixes


def import_paths(folder):
    """Every path the import system may load from FOLDER on sys.path, as (path, kind): the folder, each folder
    below it that an import can name (a package, a namespace package, __pycache__), and each file with an
    importable suffix in those, at any depth. A link among them is listed as a file, so owned() refuses it
    whatever it points to; folders whose names no import can spell (data, .git) are not descended."""
    out = [(folder, "dir")]
    for name in sorted(os.listdir(folder)):
        p = os.path.join(folder, name)
        if os.path.islink(p):
            if name.isidentifier() or name.endswith(SUFFIXES):
                out.append((p, "file"))
        elif os.path.isdir(p):
            if name.isidentifier():
                out += import_paths(p)
        elif name.endswith(SUFFIXES):
            out.append((p, "file"))
    return out


def inside(top, base, rel, what, fix):
    """REL (relative to BASE) as an absolute path, refused unless it stays inside TOP once resolved and no
    part of it below BASE is a link."""
    if not isinstance(rel, str) or not rel or os.path.isabs(rel) or rel.startswith("~"):
        raise PluginError("input.invalid", f"{what} must be a relative path, not {rel!r}",
                          "paths in schematic.toml are relative to that file", fix)
    full = os.path.normpath(os.path.join(base, rel))
    if os.path.realpath(full) != full or not full.startswith(top + os.sep):
        raise PluginError("plugin.unsafe", f"{what} {rel} resolves outside {top} or through a link",
                          "everything a run reads or writes stays inside the repository of schematic.toml", fix)
    return full


def check_config(path, fix):
    """CONFIG's real path and its repository's toplevel, refused unless it is a regular file of this user."""
    why = owned(path, "file")
    if why:
        code = "input.invalid" if why == "does not exist" else "plugin.unsafe"
        raise PluginError(code, f"{path} {why}", "CONFIG is a schematic.toml in a git checkout of this user", fix)
    real = os.path.realpath(path)
    top = toplevel(os.path.dirname(real))
    if top is None:
        raise PluginError("input.invalid", f"{path} is not inside a git repository",
                          "the plugin must resolve inside the git toplevel of CONFIG's repository", fix)
    return real, top


def load(config_path, rel, top, fix):
    """The plugin module at REL (relative to CONFIG's folder), loaded from its file after the checks above."""
    path = inside(top, os.path.dirname(config_path), rel, "plugin", fix)
    folder = os.path.dirname(path)
    if not path.endswith(".py"):
        raise PluginError("input.invalid", f"plugin {rel} is not a Python file", "plugin names a .py module", fix)
    why = owned(path, "file")
    if why:
        raise PluginError("input.invalid" if why == "does not exist" else "plugin.unsafe", f"{path} {why}",
                          "the plugin is this user's own regular file", fix)
    seen = {}
    for p, kind in [(path, "file")] + import_paths(folder):
        why = owned(p, kind)
        if why:
            raise PluginError("plugin.unsafe", f"{p} {why}",
                              "everything import can load from the plugin's folder (modules, packages, __pycache__, "
                              "extension modules) is this user's own, no link, not writable by group or others", fix)
        seen[p] = _identity(os.lstat(p))
    guard = Guard(folder, seen, fix)
    spec = importlib.util.spec_from_file_location("odw_sch_plugin", path, loader=_Loader(path, guard))
    mod = importlib.util.module_from_spec(spec)
    with guard:
        try:
            spec.loader.exec_module(mod)
        except PluginError:
            guard.purge()
            raise
        except Exception as e:                      # noqa: BLE001 a plugin error is reported, not raised
            guard.purge()
            raise PluginError("plugin.failed", f"{rel} failed to load: {type(e).__name__}: {e}",
                              "run the plugin's own tests", fix) from e
    version = getattr(mod, "API", None)
    if version != API:
        raise PluginError("plugin.api", f"{rel} declares API = {version!r}; this engine runs plugin API {API}",
                          "a plugin names the API it was written for, and the engine runs only that one",
                          f"set API = {API} in {rel} after following the changes in "
                          "electronics/docs/specs/schematic-generator.md, or use the tools release it was written for")
    if not callable(getattr(mod, "build", None)):
        raise PluginError("input.invalid", f"{rel} has no build(proj, api)", "a plugin defines build(proj, api)", fix)
    return mod, guard


def _identity(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)


class _Loader(importlib.abc.Loader):
    """Runs one .py module of the plugin's folder from the file descriptor it checks: opened without following a
    link, fstat'ed, and refused unless it is the file the check saw; compiled from those bytes, never cached."""

    def __init__(self, path, guard):
        self.path, self.guard = path, guard

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        try:
            fd = os.open(self.path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        except OSError as e:
            raise self.guard.unsafe(self.path, f"cannot be opened as a regular file ({e.strerror})") from None
        with os.fdopen(fd, "rb") as fh:
            st = os.fstat(fh.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
                raise self.guard.unsafe(self.path, "is not this user's own regular file")
            if self.guard.seen.get(self.path) != _identity(st):
                raise self.guard.unsafe(self.path, "changed or appeared after the check")
            source = fh.read()
        exec(compile(source, self.path, "exec", dont_inherit=True), module.__dict__)   # noqa: S102 the checked plugin


class Guard(importlib.abc.MetaPathFinder):
    """While a plugin loads and builds: its folder first on sys.path (namespace packages), and this finder first
    on sys.meta_path, so a module of the folder loads only through _Loader; a name the folder holds only as
    bytecode or a compiled module is refused. purge() drops the folder's modules from sys.modules."""

    def __init__(self, folder, seen, fix):
        self.folder, self.seen, self.fix = folder, seen, fix

    def unsafe(self, path, why):
        return PluginError("plugin.unsafe", f"{path} {why}", "a plugin's modules are loaded exactly as checked: "
                           "nothing in its folder changes while odw sch runs", self.fix)

    def find_spec(self, name, path=None, target=None):
        leaf = name.rpartition(".")[2]
        for d in [self.folder] if path is None else list(path):   # top level, or a package's folders
            d = os.path.abspath(d)
            if d != self.folder and not d.startswith(self.folder + os.sep):
                continue
            base = os.path.join(d, leaf)
            init = os.path.join(base, "__init__.py")
            if os.path.isdir(base) and os.path.lexists(init):
                return importlib.util.spec_from_file_location(name, init, loader=_Loader(init, self),
                                                              submodule_search_locations=[base])
            if os.path.lexists(base + ".py"):
                return importlib.util.spec_from_file_location(name, base + ".py", loader=_Loader(base + ".py", self))
            if any(os.path.lexists(base + suf) for suf in SUFFIXES):
                raise self.unsafe(base, "exists only as bytecode or a compiled module; a plugin loads from .py source")
        return None

    def __enter__(self):
        sys.path.insert(0, self.folder)
        sys.meta_path.insert(0, self)
        return self

    def __exit__(self, *exc):
        if self in sys.meta_path:
            sys.meta_path.remove(self)
        if self.folder in sys.path:
            sys.path.remove(self.folder)
        return False

    def purge(self):
        for name, m in list(sys.modules.items()):
            f = getattr(m, "__file__", None) or ""
            if f.startswith(self.folder + os.sep):
                del sys.modules[name]


class Api:
    """What build(proj, api) receives (plugin API 1). Paths are relative to CONFIG's folder."""

    version = API

    def __init__(self, engine, settings, config_dir, top, check, scratch):
        self._engine, self.settings, self.config_dir, self.top = engine, settings, config_dir, top
        self.check, self._scratch = check, scratch
        self.options = dict(settings.get("options", {}))
        self.written, self.removed = [], []
        from . import config, drawparts, drawtables, files, grid, hierarchy, layout, library, sheet, sx
        self.config, self.drawparts, self.drawtables, self.files = config, drawparts, drawtables, files
        self.grid, self.hierarchy, self.layout, self.library = grid, hierarchy, layout, library
        self.sheet, self.sx = sheet, sx

    def source(self, rel):
        """The real path of an input the plugin reads, inside the repository."""
        return inside(self.top, self.config_dir, rel, "input", self._engine.fix)

    def path(self, rel):
        """Where this run writes REL: the file itself, or its copy in the check's scratch folder."""
        real = inside(self.top, self.config_dir, rel, "output", self._engine.fix)
        if not self.check:
            return real
        return os.path.join(self._scratch, os.path.relpath(real, self.top))

    def write(self, rel, text):
        """Write one output (text, UTF-8) and record it for the check."""
        out = self.path(rel)
        if os.path.lexists(out) and os.path.islink(out):
            raise PluginError("plugin.unsafe", f"output {rel} is a symbolic link", "outputs are regular files",
                              self._engine.fix)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        try:      # never through a link, even one made after the checks above
            fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o644)
        except OSError as e:
            raise PluginError("plugin.unsafe", f"output {rel} cannot be written as a regular file ({e.strerror})",
                              "outputs are regular files", self._engine.fix) from None
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        norm = os.path.normpath(rel)
        if norm not in self.written:
            self.written.append(norm)
        return out

    def remove(self, rel):
        """An output that must not exist (a stale one): removed, or reported by the check when present."""
        real = inside(self.top, self.config_dir, rel, "output", self._engine.fix)
        self.removed.append(os.path.normpath(rel))
        if not self.check and os.path.lexists(real):
            os.remove(real)

    def read(self, rel):
        """An output as this run left it (written in it), else as it is in the repository; None when absent."""
        out = self.path(rel)
        src = out if os.path.exists(out) else inside(self.top, self.config_dir, rel, "input", self._engine.fix)
        if not os.path.exists(src):
            return None
        with open(src, encoding="utf-8") as fh:
            return fh.read()

    def configure(self, **board):
        """Finish the run's configuration with what only the plugin knows (rails, catalog, on_place,
        second_sources, layout_debug) and load the libraries. Call it before the first sheet."""
        return self._engine.configure(self, **board)

    def render(self, proj):
        """Write every sheet of the project (Project.render) under its file name."""
        for s in proj.sheets:
            self.write(s.name, proj.render(s))
