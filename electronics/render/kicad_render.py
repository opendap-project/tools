"""odw render's KiCad adapters (RFC 0021 §3): `kicad-sch` and `kicad-pcb`, both through kicad-cli.

kicad-cli runs with a fresh KICAD_CONFIG_HOME that holds only the source's declared colour theme, so a
maintainer's own KiCad settings never reach an output (§5.1). kicad-cli is $KICAD_CLI, else KiCad.app's
($KICAD_APP, default /Applications/KiCad/KiCad.app), else the first on PATH. A source in a component that pins libs
(component.toml [consumes] libs) runs with ODAP_LIBS_DIR set to the pinned checkout, and its theme, drawing sheet
and 3D models may name "${ODAP_LIBS_DIR}/..." (pcb/consumes.py).
"""
import json
import os
import re
import shutil
import subprocess
import sys

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "core", "kicad"))
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pcb"))
import consumes  # noqa: E402  the libs pin: ODAP_LIBS_DIR and the paths that use it (D-LIBS-PIN)
import kicadcli  # noqa: E402  the one kicad-cli locator (HL-11)
import normalize  # noqa: E402
import sheettree  # noqa: E402  the sheets a root schematic reaches
from normalize import read_bytes

DEFAULT_LAYERS_EXTRA = ["F.Silkscreen", "B.Silkscreen", "F.Fab", "B.Fab"]
# view -> kicad-cli pcb render arguments; fixed, never the program's last session (§5.3)
VIEWS = {
    "top": ["--side", "top"],
    "bottom": ["--side", "bottom"],
    "iso-front": ["--side", "top", "--rotate", "-45,0,45"],
    "iso-back": ["--side", "bottom", "--rotate", "-45,0,45"],
}


class Unavailable(Exception):
    """The program an adapter needs is missing: `render.unavailable`."""


def kicad_cli():
    return kicadcli.cli()


def model_dir(cli):
    """KiCad's stock 3D models (KICAD10_3DMODEL_DIR): the environment's, else beside the app's kicad-cli."""
    if os.environ.get("KICAD10_3DMODEL_DIR"):
        return os.environ["KICAD10_3DMODEL_DIR"]
    contents = os.path.dirname(os.path.dirname(os.path.realpath(cli)))
    return os.path.join(contents, "SharedSupport", "3dmodels")


def version():
    cli = kicad_cli()
    if not cli:
        return None
    r = subprocess.run([cli, "--version"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    return r.stdout.strip() or None


def _run(cmd, env):
    r = subprocess.run(cmd, capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise RuntimeError("%s failed (exit %d): %s" % (" ".join(cmd[:4]), r.returncode, (r.stderr or r.stdout).strip()[-400:]))


def _env(work, theme, path):
    """kicad-cli's environment for the source at PATH: no GIT_*, ODAP_LIBS_DIR from its component's pin, and a fresh
    configuration that holds only THEME."""
    cfg = os.path.join(work, "kicad-config")
    colors = os.path.join(cfg, "10.0", "colors")
    os.makedirs(colors, exist_ok=True)
    if theme:
        shutil.copyfile(theme, os.path.join(colors, os.path.basename(theme)))
    env = {k: v for k, v in consumes.kicad_env(path).items() if not k.startswith("GIT_")}
    env["KICAD_CONFIG_HOME"] = cfg
    return env


def _theme_args(theme):
    return ["--theme", os.path.splitext(os.path.basename(theme))[0]] if theme else []


def _project(path):
    return os.path.splitext(path)[0] + ".kicad_pro"


def theme_path(comp, theme):
    """A source's kicad_theme, resolved: relative to the component folder COMP, or "${ODAP_LIBS_DIR}/..." in the
    libs release the component pins."""
    t = consumes.expand(theme, comp)
    return os.path.normpath(t if os.path.isabs(t) else os.path.join(comp, t))


class Unsafe(Exception):
    """A project's sheet reached through a link (core/kicad/sheettree.py refuses it)."""


def sheet_files(root):
    """The root sheet and every sheet it reaches, relative to its folder (core/kicad/sheettree.py: a Sheetfile
    resolves against the folder of the sheet that holds it); Unsafe for a sheet reached through a link."""
    try:
        return sheettree.files(root)
    except ValueError as e:
        raise Unsafe(f"{root}: {e}") from None


def _text_vars(pro):
    try:
        with open(pro, encoding="utf-8") as fh:
            return json.load(fh).get("text_variables", {}) or {}
    except (OSError, ValueError):
        return {}


def _page_layout(path):
    """The project's `page_layout_descr_file` as written (variables unexpanded); "" for KiCad's default."""
    try:
        with open(_project(path), encoding="utf-8") as fh:
            return (json.load(fh).get("schematic", {}) or {}).get("page_layout_descr_file", "") or ""
    except (OSError, ValueError):
        return ""


def drawing_sheet(path):
    """The project's drawing sheet (`page_layout_descr_file`), resolved; None for KiCad's default."""
    f = _page_layout(path)
    if not f:
        return None
    folder = os.path.dirname(os.path.abspath(path))
    f = consumes.expand(f, folder, _text_vars(_project(path)))
    return os.path.normpath(f if os.path.isabs(f) else os.path.join(folder, f))


def board_models(pcb, cli):
    """Every 3D model the board references: {variable path: resolved path}."""
    with open(pcb, encoding="utf-8") as fh:
        refs = sorted(set(re.findall(r'\(model "([^"]+)"', fh.read())))
    folder = os.path.dirname(os.path.abspath(pcb))
    names = dict(_text_vars(_project(pcb)), KICAD10_3DMODEL_DIR=model_dir(cli) if cli else "")
    out = {}
    for ref in refs:
        p = consumes.expand(ref, folder, names)  # variables may name variables (OPENDAP_KICAD_3DMODELS)
        out[ref] = os.path.normpath(p if os.path.isabs(p) else os.path.join(folder, p))
    return out


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "root"


class Sch:
    type = "kicad-sch"
    extensions = (".kicad_sch",)
    defaults = {"kicad_theme": ""}

    def program(self):
        return ("kicad", version()) if kicad_cli() else None

    def inputs(self, comp, src):
        path = os.path.join(comp, src["path"])
        folder = os.path.dirname(src["path"])
        files = [os.path.join(folder, f) for f in sheet_files(path)] + [_project(src["path"])]
        out = {f: os.path.join(comp, f) for f in files}
        if src["kicad_theme"]:
            out[src["kicad_theme"]] = theme_path(comp, src["kicad_theme"])
        wks = drawing_sheet(path)
        if wks:
            rel = os.path.relpath(wks, comp)
            # outside the component (libs): keyed as the project writes it, so the stamp names no machine path
            out[rel if not rel.startswith("..") else _page_layout(path)] = wks
        return out

    def generate(self, comp, src, work):
        cli = kicad_cli()
        if not cli:
            raise Unavailable("kicad-cli not found (install KiCad 10 or set KICAD_CLI)")
        theme = theme_path(comp, src["kicad_theme"]) if src["kicad_theme"] else ""
        path = os.path.join(comp, src["path"])
        env = _env(work, theme, path)
        out = {}
        pdf = os.path.join(work, "schematic.pdf")
        _run([cli, "sch", "export", "pdf", *_theme_args(theme), "-o", pdf, path], env)
        out["schematic.pdf"] = normalize.pdf(read_bytes(pdf))
        svgdir = os.path.join(work, "svg")
        _run([cli, "sch", "export", "svg", *_theme_args(theme), "-o", svgdir, path], env)
        stem = os.path.splitext(os.path.basename(path))[0]
        for f in sorted(os.listdir(svgdir)):
            name = os.path.splitext(f)[0]
            name = name[len(stem):] if name.startswith(stem) else name
            out["schematic/%s.svg" % _slug(name)] = normalize.svg(read_bytes(os.path.join(svgdir, f)))
        return out


class Pcb:
    type = "kicad-pcb"
    extensions = (".kicad_pcb",)
    defaults = {"kicad_theme": "", "layers": [], "views": list(VIEWS), "size": [1600, 1200], "glb": False}

    def program(self):
        return ("kicad", version()) if kicad_cli() else None

    def inputs(self, comp, src):
        out = {f: os.path.join(comp, f) for f in (src["path"], _project(src["path"]))}
        if src["kicad_theme"]:
            out[src["kicad_theme"]] = theme_path(comp, src["kicad_theme"])
        out.update(board_models(os.path.join(comp, src["path"]), kicad_cli()))
        return out

    def layers(self, path, src):
        if src["layers"]:
            return list(src["layers"])
        with open(path, encoding="utf-8") as fh:
            head = fh.read(20000)
        copper = re.findall(r'\(\d+ "((?:F|B|In\d+)\.Cu)" (?:signal|power|mixed|jumper)', head)
        return copper + DEFAULT_LAYERS_EXTRA

    def generate(self, comp, src, work):
        cli = kicad_cli()
        if not cli:
            raise Unavailable("kicad-cli not found (install KiCad 10 or set KICAD_CLI)")
        theme = theme_path(comp, src["kicad_theme"]) if src["kicad_theme"] else ""
        path = os.path.join(comp, src["path"])
        env = _env(work, theme, path)
        stem, out = os.path.splitext(os.path.basename(path))[0], {}
        svgdir = os.path.join(work, "pcb")
        _run([cli, "pcb", "export", "svg", "--mode-multi", "--layers", ",".join(self.layers(path, src)),
              "--cl", "Edge.Cuts", "--page-size-mode", "2", "--exclude-drawing-sheet", *_theme_args(theme),
              "-o", svgdir, path], env)
        for f in sorted(os.listdir(svgdir)):
            name = os.path.splitext(f)[0]
            name = name[len(stem) + 1:] if name.startswith(stem + "-") else name
            out["pcb/%s.svg" % name] = normalize.svg(read_bytes(os.path.join(svgdir, f)))
        w, h = src["size"]
        for view in src["views"]:
            png = os.path.join(work, view + ".png")
            _run([cli, "pcb", "render", *VIEWS[view], "--width", str(w), "--height", str(h), "--quality", "basic",
                  "--background", "opaque", "-o", png, path], env)
            out["render/%s.png" % view] = normalize.png(read_bytes(png))
        if src["glb"]:
            glb = os.path.join(work, stem + ".glb")
            _run([cli, "pcb", "export", "glb", "-o", glb, path], env)
            out[stem + ".glb"] = read_bytes(glb)
        return out

    def check_options(self, src):
        bad = [v for v in src["views"] if v not in VIEWS]
        return "unknown views %s (the views are %s)" % (", ".join(bad), ", ".join(VIEWS)) if bad else None
