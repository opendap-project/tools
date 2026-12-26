"""A board plugin and what the engine hands it: the safe loader and the Api (plugin API 1).

The plugin is a Python module named by schematic.toml (`plugin`, relative to that file) that defines
`API = 1` and `build(proj, api)`. It is loaded from its file path only. Before it runs, CONFIG, the plugin's
folder and every module file in it must be regular files and folders (no links), this user's, and inside the
git toplevel of CONFIG's repository; its folder is on sys.path only while it loads and builds, for its sibling
imports. Spec: electronics/docs/specs/schematic-generator.md.
"""

from __future__ import annotations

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
    return None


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
    for p, kind in [(folder, "dir")] + [(os.path.join(folder, f), "file") for f in sorted(os.listdir(folder))
                                        if f.endswith(".py")] + [(path, "file")]:
        why = owned(p, kind)
        if why:
            raise PluginError("input.invalid" if why == "does not exist" else "plugin.unsafe", f"{p} {why}",
                              "the plugin's folder and its modules are this user's own regular files", fix)
    spec = importlib.util.spec_from_file_location("odw_sch_plugin", path)
    mod = importlib.util.module_from_spec(spec)
    with on_path(folder):
        try:
            spec.loader.exec_module(mod)
        except Exception as e:                      # noqa: BLE001 a plugin error is reported, not raised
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
    return mod, folder


class on_path:
    """FOLDER first on sys.path for the plugin's sibling imports, removed again afterwards."""

    def __init__(self, folder):
        self.folder = folder

    def __enter__(self):
        sys.path.insert(0, self.folder)

    def __exit__(self, *exc):
        if self.folder in sys.path:
            sys.path.remove(self.folder)
        return False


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
        with open(out, "w", encoding="utf-8") as fh:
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
