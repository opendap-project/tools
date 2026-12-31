"""Run a board's simulation regression checks (ngspice) against limits from its constraints and ADRs.

Usage:
    odw sim [run] [PATH] [--only GLOB]... [--json] [--report FILE] [--fetch]
                [--allow-missing-models] [--dry-run]
    odw sim list [PATH] [--json]
    odw sim fetch [PATH] [--dry-run]
    odw sim batch STUDY --cases FILE|- [--json] [--force] [--dry-run]

PATH is a repository (its studies/<domain>/<study>/checks.toml and, until the last one moves, its
sim/<study>/checks.toml are run), a folder of studies (*/checks.toml and */*/checks.toml) or one
study (checks.toml). Default: the current folder.

run    runs every check, prints a pass/fail table and writes a JSON report (default
       <sim folder>/results/regression.json; results/ is never committed). --json prints the
       report instead of the table. --only keeps the checks whose "study/id" matches GLOB.
       --fetch first fetches missing models. A check whose model is missing is "blocked",
       which fails the run unless --allow-missing-models.
list   prints the checks without running them (--json: opendap.sim-checks/v1, its items and models,
       each model with its source and, from libs, the pinned tag).
batch  renders and runs a study's sweep cases and keeps their data files (format below).
fetch  fetches the models the checks declare into the study, each verified by sha256 and required
       to be ignored by git (models are never committed): a vendor model through odw parts sync
       (libs parts/manifest.toml) and the parts cache; a libs model (source = "libs") from the libs
       release the study's component pins in component.toml ([consumes] libs), at that tag.

checks.toml (one per study, next to its netlists):

    version = 1

    [[model]]                        # optional: a vendor file a check needs
    id = "tps62136"
    manufacturer = "Texas Instruments"
    mpn = "TPS62136"                 # its entry in libs parts/manifest.toml
    file = "SLVMC09.zip"             # the file in the parts cache
    member = "TPS62136_PSPICE_TRANS/TPS62136_TRANS.lib"   # inside the archive (optional)
    dest = "models/TPS62136_TRANS.lib"                    # relative to the study, git-ignored
    sha256 = "…"                     # of dest

    [[model]]                        # optional: an open model from the libs release the component pins
    id = "dcs-buck-generic"
    source = "libs"                  # default "parts" (the vendor file above)
    path = "spice/dcs-buck-generic.lib"   # in the libs release, relative, no ..
    dest = "models/dcs-buck-generic.lib"  # relative to the study, git-ignored
    sha256 = "…"                     # of dest

    [[check]]
    id = "inverter-peak-current"
    description = "…"                # optional
    netlist = "tps65131-dc-load.cir" # run as ngspice -b in the study folder; or
    # command = ["uv", "run", "run.py", "step903"]   # any program, run in the study folder
    params = { vin = 2.9 }           # netlist only: overrides of existing .param values
    measure = "inv_pct"              # value of an output line "inv_pct = <number>" (.meas, print)
    # pattern = '^SUP=1 +\\S+ +(\\S+)'   # or: a regex whose first group is the value
    reduce = "max"                   # first (default) | last | min | max | all
    min = 0.0                        # at least one of min, max
    max = 80.0
    unit = "%"                       # optional, for the report
    source = "BRD-049"               # required: the constraint, ADR or requirement the limit is from
    models = ["tps62136"]            # optional: [[model]] ids it needs
    timeout = 600                    # optional, seconds (default 1800)

--dry-run (run, fetch) names the checks, report and models it would run, write and fetch, and does none of
it (example: odw sim --dry-run). Errors carry a dotted code, a hint and a fix (toolkit-host's odw.clikit).

Environment: JOBS (parallel runs, default 2), NGSPICE (the ngspice binary, default ngspice).
Exit status: 0 every check passed, 1 a check failed, errored or is blocked, 2 usage error.
Standard library only (Python 3.11 or later).
"""
import concurrent.futures as cf
import fnmatch
import json
import os
import sys
import time

if sys.version_info < (3, 11):
    sys.exit("odw sim: Python 3.11 or later is needed (tomllib)")

sys.path.append(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "core"))  # core/: clihost (HL-71); last: core/kicad never shadows
from clihost import load, summary  # noqa: E402
import ngspice  # noqa: E402
from runner import run_check  # noqa: E402
from study import ConfigError, describe_model, discover, fetch_model, load_study  # noqa: E402

TOOL = "odw sim"
clikit = load(TOOL)


# ---------------------------------------------------------------- output


def fmt(v):
    return "" if v is None else f"{v:.4g}"


def table(results):
    rows = [("study", "check", "value", "min", "max", "unit", "source", "status")]
    for r in results:
        val = fmt(r.get("value"))
        if r.get("values"):
            val = f"{fmt(min(r['values']))}..{fmt(max(r['values']))}"
        rows.append((r["study"], r["id"], val, fmt(r.get("min")), fmt(r.get("max")),
                     r.get("unit", ""), r["source"], r["status"].upper()))
    w = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    lines = ["  ".join(cell.ljust(w[i]) for i, cell in enumerate(row)).rstrip() for row in rows]
    lines.insert(1, "  ".join("-" * x for x in w))
    for r in results:
        if r.get("detail"):
            lines.append(f"{r['study']}/{r['id']}: {r['detail']}")
    return "\n".join(lines)


# ---------------------------------------------------------------- commands


def parse(argv):
    opts = {"cmd": "run", "path": ".", "only": [], "json": False, "report": None, "fetch": False,
            "allow_missing": False, "dry_run": False}
    args = list(argv)
    if args and args[0] in ("run", "list", "fetch"):
        opts["cmd"] = args.pop(0)
    paths = []
    while args:
        a = args.pop(0)
        if a == "--only" and args:
            opts["only"].append(args.pop(0))
        elif a == "--report" and args:
            opts["report"] = args.pop(0)
        elif a == "--json":
            opts["json"] = True
        elif a == "--fetch":
            opts["fetch"] = True
        elif a == "--allow-missing-models":
            opts["allow_missing"] = True
        elif a == "--dry-run":
            opts["dry_run"] = True
        elif a.startswith("-"):
            return None
        else:
            paths.append(a)
    if len(paths) > 1:
        return None
    if paths:
        opts["path"] = paths[0]
    return opts


def main(argv):
    if argv and argv[0] in ("-h", "--help", "help"):
        print(f"{TOOL}: {summary(clikit, 'sim')}\n" + __doc__.split("\n", 1)[1] + "\n" + ngspice.__doc__.split("\n", 2)[2])
        return 0
    fail = lambda code, msg, hint, fix, status=1: clikit.report(  # noqa: E731
        TOOL, clikit.CliError(code, msg, hint, fix, status), "--json" in argv)
    if argv and argv[0] == "batch":
        return ngspice.batch_main(argv[1:], TOOL, fail)
    opts = parse(argv)
    if opts is None or not os.path.isdir(opts["path"]):
        return fail("input.invalid", "bad arguments" if opts is None else f"no folder {opts['path']}",
                    "one PATH at most, and only the flags --help lists", f"{TOOL} --help", 2)
    base, files = discover(opts["path"])
    if not files:
        return fail("checks.not_found", f"no checks.toml under {opts['path']}",
                    "a study keeps its checks in studies/<domain>/<study>/checks.toml", f"{TOOL} list PATH")
    models, checks = {}, []
    try:
        for f in files:
            m, c = load_study(f)
            models[os.path.dirname(f)] = m
            checks += c
    except ConfigError as e:
        return fail("checks.invalid", str(e), "the checks.toml format is in odw sim --help", f"{TOOL} --help")
    if opts["only"]:
        checks = [c for c in checks if any(fnmatch.fnmatch(f"{c['study']}/{c['id']}", g) for g in opts["only"])]
    log = lambda s: s and print(s, file=sys.stderr)

    if opts["cmd"] == "list":
        if opts["json"]:
            print(json.dumps({"schema": "opendap.sim-checks/v1",
                              "items": [{k: v for k, v in c.items() if k != "dir"} for c in checks],
                              "models": [describe_model(d, m) for d, ms in models.items() for m in ms.values()]},
                             indent=2))
        else:
            for c in checks:
                lim = " ".join(f"{k} {c[k]:g}" for k in ("min", "max") if k in c)
                print(f"{c['study']}/{c['id']}: {c.get('measure') or 'pattern'} {lim} {c.get('unit', '')} [{c['source']}]")
        return 0

    if opts["cmd"] == "fetch" or opts["fetch"]:
        needed = {(c["dir"], mid) for c in checks for mid in c.get("models", [])}
        if opts["cmd"] == "fetch":
            needed = {(d, mid) for d, ms in models.items() for mid in ms}
        if opts["dry_run"]:
            for d, mid in sorted(needed):
                m = describe_model(d, models[d][mid])
                origin = (f"libs {m['tag'] or '(no pin)'} {m['path']}" if m["source"] == "libs"
                          else f"the parts cache {m['manufacturer']} {m['mpn']} {m['file']}")
                print(f"{TOOL}: would fetch {m['study']}/{mid} from {origin}", file=sys.stderr)
            if opts["cmd"] == "fetch":
                return 0
        ok = True
        for d, mid in sorted(needed):
            state = fetch_model(d, models[d][mid], log)
            print(f"{os.path.basename(d)}/{mid}: {state}", file=sys.stderr)
            ok = ok and state == "ok"
        if opts["cmd"] == "fetch":
            return 0 if ok else 1

    if opts["dry_run"]:
        for c in checks:
            print(f"{TOOL}: would run {c['study']}/{c['id']}", file=sys.stderr)
        report = opts["report"] or os.path.join(base, "results", "regression.json")
        print(f"{TOOL}: would write {report}", file=sys.stderr)
        return 0
    jobs = max(1, int(os.environ.get("JOBS", "2")))
    with cf.ThreadPoolExecutor(jobs) as ex:
        results = list(ex.map(lambda c: run_check(c, models[c["dir"]]), checks))
    failed = [r for r in results if r["status"] in ("fail", "error")
              or (r["status"] == "blocked" and not opts["allow_missing"])]
    report = {
        "schema": "opendap.sim-report/v1",
        "ok": not failed,
        "ngspice": ngspice.version(),
        "time": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "counts": {s: sum(r["status"] == s for r in results) for s in ("pass", "fail", "error", "blocked")},
        "checks": results,
    }
    path = opts["report"] or os.path.join(base, "results", "regression.json")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w") as f:
        json.dump(report, f, indent=2)
    if opts["json"]:
        print(json.dumps(report, indent=2))
    else:
        print(table(results))
        c = report["counts"]
        print(f"\n{c['pass']} passed, {c['fail']} failed, {c['error']} errors, {c['blocked']} blocked"
              f" — report: {path if os.path.relpath(path).startswith('..') else os.path.relpath(path)}")
    return 0 if report["ok"] else 1
