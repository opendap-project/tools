"""odw pcb floorplan: a board's zones, area budget per zone and side, and a KiCad study board, from data.

Run by bin/odw-pcb with KiCad's Python (pcbnew); the configuration is read through python3 (tomllib).
    floorplan.py CONFIG [--out DIR] [--json] [--dry-run]

CONFIG is the study's floorplan TOML (format: docs/specs/floorplan-tool.md). Writes into DIR (default: the
configuration's folder): <name>.result.json (the budget), <name>.kicad_pcb, <name>.kicad_pro and
<name>.kicad_dru (a copy of the configuration's `dru`). The footprints come from ODAP_KICAD_LIB_DIR, else
${ODAP_LIBS_DIR}/kicad (the wrapper sets it from the component's pinned libs release).
Exit status: 0 written, 2 usage, configuration or KiCad error.
"""
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from budget import BudgetError, area_budget  # noqa: E402

READ = "import json, sys, tomllib; json.dump(tomllib.load(open(sys.argv[1], 'rb')), sys.stdout)"


def fail(code, message, as_json):
    if as_json:
        print(json.dumps({"schema": "opendap.error/v1", "tool": "odw pcb floorplan", "code": code,
                          "message": message}))
    print("odw pcb floorplan: %s: %s" % (code, message), file=sys.stderr)
    return 2


def load_config(path):
    py = os.environ.get("ODAP_PYTHON") or os.environ.get("ODAPKIT_PYTHON3") or "python3"
    p = subprocess.run([py, "-c", READ, path], capture_output=True, text=True)
    if p.returncode:
        raise ValueError(p.stderr.strip().splitlines()[-1] if p.stderr.strip() else "unreadable")
    cfg = json.loads(p.stdout)
    for k in ("name", "copper_layers", "outline", "origin", "front_layers", "zones", "pocket", "hole_keepout",
              "budget", "dru", "project"):
        if k not in cfg:
            raise ValueError("'%s' is required" % k)
    return cfg


def kicad_lib():
    lib = os.environ.get("ODAP_KICAD_LIB_DIR")
    if not lib and os.environ.get("ODAP_LIBS_DIR"):
        lib = os.path.join(os.environ["ODAP_LIBS_DIR"], "kicad")
    return lib


def write_outputs(cfg, out, budget, board, dru):
    name = cfg["name"]
    board.save(os.path.join(out, name + ".kicad_pcb"))
    shutil.copyfile(dru, os.path.join(out, name + ".kicad_dru"))
    with open(os.path.join(out, name + ".kicad_pro"), "w") as fh:
        json.dump(dict({"meta": {"filename": name + ".kicad_pro", "version": 3}}, **cfg["project"]), fh, indent=2)
        fh.write("\n")
    with open(os.path.join(out, name + ".result.json"), "w") as fh:
        json.dump(budget, fh, indent=1, sort_keys=True)
        fh.write("\n")


def summary(budget):
    for z, r in budget["zones"].items():
        print("%-10s need %7.1f mm2 | back %6.1f (band %5.1f %% of %5.1f) %5.1f %% | front %6.1f %5s %%" % (
            z, r["board_need_mm2"], r["back_area_mm2"], r["band_use_pct"] or 0, r["back_band_mm2"],
            r["back_use_pct"] or 0, r["front_area_mm2"], r["front_use_pct"]))
    print("total need %.0f mm2 of %.0f (%.0f %%)" % (budget["total_need_mm2"], budget["board_both_sides_mm2"],
                                                  budget["total_use_pct"]))


def main(argv):
    as_json, dry, out, paths = "--json" in argv, "--dry-run" in argv, None, []
    args = [a for a in argv if a not in ("--json", "--dry-run")]
    while args:
        a = args.pop(0)
        if a == "--out" and args:
            out = args.pop(0)
        elif a.startswith("-"):
            return fail("input.invalid", "unknown flag %s" % a, as_json)
        else:
            paths.append(a)
    if len(paths) != 1 or not os.path.isfile(paths[0]):
        return fail("input.invalid", "one floorplan configuration (a .toml file) is needed", as_json)
    try:
        cfg = load_config(paths[0])
    except ValueError as e:
        return fail("config.invalid", "%s: %s" % (paths[0], e), as_json)
    base = os.path.dirname(os.path.abspath(paths[0]))
    out = os.path.abspath(out or base)
    dru = os.path.join(base, cfg["dru"])
    if not os.path.isfile(dru):
        return fail("config.invalid", "dru %s not found" % dru, as_json)
    files = [os.path.join(out, cfg["name"] + e) for e in (".result.json", ".kicad_pcb", ".kicad_pro", ".kicad_dru")]
    if dry:
        for f in files:
            print("odw pcb floorplan: would write %s" % f, file=sys.stderr)
        if as_json:
            print(json.dumps({"schema": "opendap.pcb-floorplan/v1", "dry_run": True, "outputs": files}, indent=1))
        return 0
    lib = kicad_lib()
    if not lib or not os.path.isdir(os.path.join(lib, "footprints")):
        return fail("libs.not_found", "no libs kicad/ folder (set ODAP_LIBS_DIR or ODAP_KICAD_LIB_DIR)", as_json)
    import pcbnew
    from board import Board
    pcbnew.KIID.SeedGenerator(cfg.get("seed", 2))
    b = Board(cfg, lib)
    try:
        b.build()
        budget = area_budget(cfg, b.courtyards())
    except (BudgetError, ValueError, KeyError) as e:
        return fail("config.invalid", str(e), as_json)
    os.makedirs(out, exist_ok=True)
    write_outputs(cfg, out, budget, b, dru)
    if as_json:
        print(json.dumps({"schema": "opendap.pcb-floorplan/v1", "outputs": files, "budget": budget}, indent=1,
                         sort_keys=True))
    else:
        summary(budget)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
