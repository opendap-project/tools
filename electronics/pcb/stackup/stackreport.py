"""The reports of odw stackup's commands (stackup.py parses the command line and dispatches here): one function per
command, which prints its table or its JSON document and returns the exit status. The computations are in
stackcheck.py, lossmodel.py and stackmodel.py."""
from __future__ import annotations

import json

from stackcheck import _select, check_class, coupling, design, validate
from stackmodel import COUPLING_KEYS, Geometry, StackupError, impedance, stack_report


def _fmt(v, nd=1):
    return "-" if v is None else (f"{v:.{nd}f}" if isinstance(v, float) else str(v))


def cmd_validate(args):
    """The solver against closed forms."""
    rep = validate()
    if args.json:
        print(json.dumps({"schema": "opendap.stackup-validate/v1", **rep}, indent=2))
    else:
        for r in rep["rows"]:
            err = "" if r["error_pct"] is None else f"{r['error_pct']:+.2f} %" + ("" if r["limit_pct"] is None else f" (limit {r['limit_pct']} %)")
            print(f"{r['case']:<44} solver {r['solver']:8.3f}  {r['formula']:<32} {r['reference']:8.3f}  {err}")
        print("validate:", "pass" if rep["ok"] else "FAIL")
    return 0 if rep["ok"] else 1


def cmd_coupling(args, doc, layers):
    """Each [[coupling]] case: both impedances and the backward crosstalk."""
    out = []
    for case in doc.get("coupling", []):
        unknown = set(case) - COUPLING_KEYS
        if unknown:
            raise StackupError(f"coupling {case.get('name')}: unknown keys {sorted(unknown)}")
        out.append(coupling(doc, layers, case))
    if args.json:
        print(json.dumps({"schema": "opendap.stackup-coupling/v1", "items": out}, indent=2))
    else:
        for o in out:
            print(f"{o['name']:<28}{'/'.join(o['layers']):<8} offset {o['offset_um']:>6.0f} µm  "
                  f"Z {o['z_a_ohm']:.1f} / {o['z_b_ohm']:.1f} Ω  Kb {o['kb_pct']:.2f} %")
    return 0


def cmd_stack(args, doc, layers):
    """The layer table, thicknesses and the file's distance and thickness checks."""
    rep = stack_report(doc, layers)
    if args.json:
        print(json.dumps({"schema": "opendap.stackup-stack/v1", **rep}, indent=2))
    else:
        print(f"{'layer':<13}{'type':<11}{'t µm':>7}{'er':>6}{'z µm':>9}  role")
        for r in rep["layers"]:
            print(f"{r['name']:<13}{r['type']:<11}{r['thickness_um']:>7.1f}"
                  f"{_fmt(r['er'], 2):>6}{r['z_top_um']:>9.1f}  {r['role'] or r['material'][:60]}")
        print(f"laminate {rep['laminate_mm']:.3f} mm, finished {rep['finished_mm']:.3f} mm")
        for r in rep["regions"]:
            print(f"region {r['name']:<16}{r['thickness_mm']:.3f} mm  ({', '.join(r['layers'])})")
        for c in rep["checks"]:
            print(("ok   " if c["ok"] else "FAIL ") + json.dumps({k: v for k, v in c.items() if k != "ok"}))
    return 0 if rep["ok"] else 1


def cmd_conductor(args, doc, layers):
    """Supply and return copper by IPC-2221B."""
    from lossmodel import conductor
    out = [conductor(doc, layers, c) for c in doc.get("conductor", [])]
    ok = all(o["ok"] is not False for o in out)
    if args.json:
        print(json.dumps({"schema": "opendap.stackup-conductor/v1", "items": out, "ok": ok}, indent=2))
    else:
        for o in out:
            print(f"{o['name']:<20}{o['layer']:<6}{o['where']:<9}{o['current_a']:>5} A  dT {o['rise_c']:g} C"
                  f"  needs {o['required_width_mm']:.2f} mm" + ("" if o.get("width_mm") is None else
                  f", drawn {o['width_mm']} mm (dT {o['rise_at_width_c']} C)"
                  + (f", {o['resistance_mohm']} mOhm, {o['drop_mv']} mV" if "drop_mv" in o else "")
                  + ("" if o["ok"] else "  FAIL")))
        print("conductor:", "pass" if ok else "FAIL")
    return 0 if ok else 1


def cmd_loss(args, doc, layers):
    """Conductor and dielectric loss of each class."""
    classes = _select(doc, args.only)
    from lossmodel import class_loss
    out = [class_loss(doc, layers, c) for c in classes]
    if args.json:
        print(json.dumps({"schema": "opendap.stackup-loss/v1", "items": out}, indent=2))
    else:
        for o in out:
            for r in o["rows"]:
                diel = ", ".join(f"tan {d['tan_delta']}: {d['db']:.2f}" for d in r["dielectric_db_per_100mm"])
                print(f"{o['name']:<20}{r['frequency_ghz']:>6g} GHz  conductor {r['conductor_db_per_100mm']:.2f} dB"
                      f"/100 mm (R' {r['r_ohm_per_m']:.0f} ohm/m)" + (f"; dielectric {diel}" if diel else ""))
    return 0


def cmd_design(args, doc, layers):
    """The free dimension of each class solved for its target."""
    classes = _select(doc, args.only)
    out = []
    for cls in classes:
        geo = design(doc, layers, cls)
        z, r = impedance(doc, layers, cls, Geometry(geo["width_um"], geo["gap_um"]))
        out.append({"name": cls["name"], **geo, "z_ohm": round(z, 2)})
    if args.json:
        print(json.dumps({"schema": "opendap.stackup-design/v1", "items": out}, indent=2))
    else:
        for o in out:
            print(f"{o['name']:<20} width_um = {o['width_um']:<7} gap_um = {_fmt(o['gap_um'])!s:<7} z_ohm = {o['z_ohm']}")
    return 0


def cmd_check(args, doc, layers):
    """Every class at its recorded geometry, with the fab corners, and the stack's checks."""
    classes = _select(doc, args.only)
    res = [check_class(doc, layers, c, not args.no_corners) for c in classes]
    stack = stack_report(doc, layers)
    ok = stack["ok"] and all(r["status"] == "pass" for r in res)
    if args.json:
        print(json.dumps({"schema": "opendap.stackup-check/v1", "stack": stack, "classes": res, "ok": ok}, indent=2))
    else:
        print(f"{'class':<20}{'layer':<6}{'ref':<10}{'W µm':>7}{'S µm':>7}{'Z Ω':>8}{'target':>8}"
              f"{'worst-case Ω':>16}  status")
        for r in res:
            wc = r.get("corners", {}).get("z_worst")
            wcs = "-" if not wc else f"{wc[0]:.1f}-{wc[1]:.1f}"
            print(f"{r['name']:<20}{r.get('layer', ''):<6}{'/'.join(r.get('reference', [])):<10}"
                  f"{_fmt(r.get('width_um')):>7}{_fmt(r.get('gap_um')):>7}{_fmt(r.get('z_ohm'), 2):>8}"
                  f"{_fmt(r.get('target_ohm')):>8}{wcs:>16}  {r['status']}"
                  + (f" ({r['reason']})" if r.get("reason") else "")
                  + (" warning" if r.get("warning") else ""))
        for c in stack["checks"]:
            if not c["ok"]:
                print("FAIL " + json.dumps(c))
        print("check:", "pass" if ok else "FAIL")
    return 0 if ok else 1


FILE_COMMANDS = {"coupling": cmd_coupling, "stack": cmd_stack, "conductor": cmd_conductor, "loss": cmd_loss,
                 "design": cmd_design, "check": cmd_check}
