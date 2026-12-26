"""odw sch generate: a KiCad schematic project written by a board plugin through the generic engine.

    generate.py generate CONFIG [--check] [--json]

CONFIG is a schematic.toml (opendap.schematic/v1; spec: electronics/docs/specs/schematic-generator.md): the
project's identity, its libraries and the plugin that draws its blocks. The run writes every output the plugin
writes (paths relative to CONFIG's folder), then reads every sheet back for its zones (CRAFT-170, -174:
schematic/craft/overlaps.py). --check writes into a scratch folder instead and compares: any output that
differs, is missing or should be gone fails. libs kicad/ is ${ODAP_LIBS_DIR}/kicad (bin/odw-sch sets it from the
component's pin) unless CONFIG names `kicad_dir`; KiCad's stock symbols are $KICAD10_SYMBOL_DIR, else KiCad.app's.

Exit status: 0 written (or current), 1 zones collide or the check finds a difference, 2 usage, configuration
or plugin error.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sys
import tempfile
import traceback
import uuid

if sys.version_info < (3, 11):
    sys.exit("odw sch: Python 3.11 or later is needed (tomllib)")

import tomllib  # noqa: E402

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.dirname(HERE))       # electronics/schematic: the gen package
from gen import config, hierarchy  # noqa: E402
from gen.plugin import Api, PluginError, check_config, inside, load  # noqa: E402

TOOL = "odw sch generate"
SCHEMA = "opendap.schematic/v1"
RESULT = "opendap.sch-generate/v1"
REQUIRED = {"project": ("name", "namespace", "date", "rev", "holder"), "libraries": ("stock", "local", "local_symbols")}
BOARD_KEYS = {"rails", "catalog", "on_place", "second_sources", "layout_debug"}


class Engine:
    def __init__(self, cfg_path, settings, top):
        self.cfg_path, self.settings, self.top = cfg_path, settings, top
        self.fix = f"$EDITOR {cfg_path}"
        self.configured = False

    def configure(self, api, **board):
        unknown = set(board) - BOARD_KEYS
        if unknown:
            raise PluginError("input.invalid", f"api.configure() takes no {', '.join(sorted(unknown))}",
                              f"it takes {', '.join(sorted(BOARD_KEYS))}", self.fix)
        p, libs = self.settings["project"], self.settings["libraries"]
        base = os.path.dirname(self.cfg_path)
        kicad = (inside(self.top, base, libs["kicad_dir"], "kicad_dir", self.fix) if "kicad_dir" in libs
                 else os.path.join(os.environ.get("ODAP_LIBS_DIR", ""), "kicad"))
        if not os.path.isdir(os.path.join(kicad, "symbols")):
            raise PluginError("input.invalid", f"no libs kicad/ at {kicad}", "ODAP_LIBS_DIR names the pinned libs "
                              "checkout (bin/odw-sch sets it from component.toml)",
                              f'ODAP_LIBS_DIR="$(python3 <tools>/electronics/pcb/consumes.py libs-dir {base})"')
        app = os.environ.get("KICAD_APP", "/Applications/KiCad/KiCad.app")
        stock = (inside(self.top, base, libs["stock_dir"], "stock_dir", self.fix) if "stock_dir" in libs else
                 os.environ.get("KICAD10_SYMBOL_DIR", os.path.join(app, "Contents", "SharedSupport", "symbols")))
        try:
            ns = uuid.UUID(p["namespace"])
        except ValueError:
            raise PluginError("input.invalid", f"project.namespace {p['namespace']!r} is not a UUID",
                              "the namespace every uuid of the project derives from", self.fix) from None
        config.configure(config.Config(
            project=p["name"], namespace=ns, date=p["date"], rev=p["rev"], holder=p["holder"],
            rails=list(board.get("rails", [])), catalog=board.get("catalog"), on_place=board.get("on_place"),
            layout_debug=bool(board.get("layout_debug")),
            libraries=config.Libraries(kicad_dir=kicad, stock_dir=stock, stock=list(libs["stock"]),
                                       local=libs["local"], local_symbols=api.path(libs["local_symbols"]),
                                       fp_stock=list(libs.get("fp_stock", [])),
                                       second_sources=dict(board.get("second_sources", {})))))
        self.configured = True
        return config.get()


def read_settings(path, fix):
    try:
        with open(path, "rb") as fh:
            s = tomllib.load(fh)
    except tomllib.TOMLDecodeError as e:
        raise PluginError("input.invalid", f"{path}: not valid TOML: {e}", "schematic.toml is TOML", fix) from None
    if s.get("schema") != SCHEMA:
        raise PluginError("input.invalid", f"{path}: schema is {s.get('schema')!r}, not {SCHEMA!r}",
                          f'the first line is schema = "{SCHEMA}"', fix)
    missing = [f"{t}.{k}" for t, keys in REQUIRED.items() for k in keys if k not in s.get(t, {})]
    if "plugin" not in s:
        missing.insert(0, "plugin")
    if missing:
        raise PluginError("input.invalid", f"{path}: missing {', '.join(missing)}",
                          "the keys are in electronics/docs/specs/schematic-generator.md", fix)
    return s


def overlaps():
    path = os.path.join(HERE, "..", "craft", "overlaps.py")
    spec = importlib.util.spec_from_file_location("_odw_sch_overlaps", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def compare(api, top):
    """The check: (rel, why) for each output that differs from, or is missing in, the repository, and each
    output to remove that is still there."""
    out = []
    for rel in api.written:
        real = inside(top, api.config_dir, rel, "output", "")
        if not os.path.exists(real):
            out.append((rel, "missing"))
            continue
        with open(real, "rb") as a, open(api.path(rel), "rb") as b:
            if a.read() != b.read():
                out.append((rel, "differs"))
    for rel in api.removed:
        if rel not in api.written and os.path.lexists(inside(top, api.config_dir, rel, "output", "")):
            out.append((rel, "stale"))
    return out


def run(cfg_arg, check):
    fix = f"$EDITOR {cfg_arg}"
    cfg_path, top = check_config(cfg_arg, fix)
    settings = read_settings(cfg_path, fix)
    engine = Engine(cfg_path, settings, top)
    mod, guard = load(cfg_path, settings["plugin"], top, fix)
    scratch = tempfile.mkdtemp(prefix="odw-sch-") if check else None
    try:
        api = Api(engine, settings, os.path.dirname(cfg_path), top, check, scratch)
        proj = hierarchy.Project()
        with guard:
            try:
                mod.build(proj, api)
            except PluginError:
                raise
            except BaseException as e:              # noqa: BLE001 the plugin's failure, with where it happened
                if isinstance(e, KeyboardInterrupt):
                    raise
                tb = traceback.format_exception(type(e), e, e.__traceback__)
                raise PluginError("plugin.failed", f"{settings['plugin']}: {type(e).__name__}: {e}\n"
                                  + "".join(tb[-3:]).rstrip(), "the plugin stopped while drawing",
                                  f"python3 -X dev {cfg_arg} (run the plugin's tests)") from None
        if not engine.configured:
            raise PluginError("plugin.failed", f"{settings['plugin']} never called api.configure()",
                              "build(proj, api) configures the run before its first sheet", fix)
        ov = overlaps()
        zones = [(rel, f) for rel in api.written if rel.endswith(".kicad_sch") for f in ov.zones(api.path(rel))]
        differs = compare(api, top) if check else []
        return {"schema": RESULT, "ok": not zones and not differs, "config": cfg_arg, "check": check,
                "written": api.written, "removed": api.removed,
                "zones": [{"file": r, "finding": f} for r, f in zones],
                "differs": [{"file": r, "why": w} for r, w in differs]}
    finally:
        guard.purge()
        if scratch:
            shutil.rmtree(scratch, ignore_errors=True)


def usage():
    print(__doc__.split("\n\n")[1], file=sys.stderr)
    return 2


def main(argv):
    if argv[:1] in (["-h"], ["--help"]):
        print(__doc__)
        return 0
    as_json = "--json" in argv
    args = [a for a in argv if a not in ("--json", "--check")]
    if len(args) != 2 or args[0] != "generate" or any(a.startswith("-") for a in args):
        return usage()
    try:
        res = run(args[1], "--check" in argv)
    except PluginError as e:
        print(f"{TOOL}: error {e.code}: {e.message}\n  hint: {e.hint}\n  fix: {e.fix}", file=sys.stderr)
        if as_json:
            print(json.dumps({"schema": "opendap.error/v1", "ok": False, "error": {
                "code": e.code, "message": e.message, "hint": e.hint, "fix": [{"command": e.fix}]}}))
        return e.status
    if as_json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        for z in res["zones"]:
            print(f"zones: {z['file']}: {z['finding']}")
        for d in res["differs"]:
            print(f"check: {d['file']}: {d['why']}")
        verb = "current" if res["check"] and res["ok"] else "written"
        print(f"{TOOL}: {len(res['written'])} files {verb}" if res["ok"] else
              f"{TOOL}: {len(res['zones'])} zone collision(s), {len(res['differs'])} difference(s)")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
