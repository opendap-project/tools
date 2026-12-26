"""ngspice for odw sim: netlist rendering, the version, and `odw sim batch`.

    odw sim batch STUDY --cases FILE|- [--json] [--force] [--dry-run]

batch renders and runs a list of cases of one study, in parallel, and keeps their results: the
sweeps a study's own script would otherwise repeat (render a netlist template with new .param
values, run ngspice, keep the data file). The script then reads the data files and computes its
tables; it never imports this module.

Cases (FILE is TOML or JSON; - reads JSON from stdin):

    version = 1
    [[case]]
    name = "r2k"                 # [A-Za-z0-9._-]+, unique: results/<name>.{cir,dat,log}
    netlist = "rc.cir"           # a template in the study
    params = { R = "2k" }        # new values for existing .param entries

Each case is rendered into STUDY/results/<name>.cir: params applied, relative .include and .lib
paths made absolute (to the study), and the netlist's one wrdata target sent to results/<name>.dat.
It runs as `ngspice -b` in the study folder, output in results/<name>.log. After a run that exits 0
with data, results/<name>.ok records the hash of the rendering and of every file it includes; a case
whose hash equals that record and whose data file exists is "cached" and does not run again (--force
runs it). results/ must be a folder inside the study (a link is refused) and no file in it is
followed through a link. A case is "error" when ngspice exits non-zero, times out or writes no data.
--json prints opendap.sim-batch/v1. JOBS sets the parallel runs (default 2), NGSPICE the binary.
Exit status: 0 every case ran or was cached, 1 a case failed, 2 usage error.
"""
import concurrent.futures as cf
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import tomllib

NGSPICE = os.environ.get("NGSPICE", "ngspice")
NAME_RE = re.compile(r"[A-Za-z0-9._-]+")
CASE_KEYS = {"name", "netlist", "params"}


class RenderError(Exception):
    pass


def apply_params(text, params):
    """New values for existing .param entries; an unknown name is an error."""
    for key, value in params.items():
        pat = re.compile(r"(?im)^(\.param\b[^\n]*?\b" + re.escape(key) + r"\s*=\s*)(\{[^}]*\}|[^\s;]+)")
        if not pat.search(text):
            raise RenderError(f"no .param {key} in the netlist")
        text = pat.sub(lambda mm: mm.group(1) + str(value), text)
    return text


def render(text, params, study, results, name):
    """A case's netlist: params applied, includes absolute, its one wrdata target in results/<name>.dat."""
    text = apply_params(text, params)
    text = re.sub(r"(?im)^(\.(?:include|lib)\s+)(\S+)",
                  lambda m: m.group(1) + (m.group(2) if os.path.isabs(m.group(2)) else os.path.join(study, m.group(2))),
                  text)
    targets = set(re.findall(r"(?im)^\s*wrdata\s+(\S+)", text))
    if len(targets) > 1:
        raise RenderError(f"{len(targets)} wrdata targets: a case writes one data file")
    return re.sub(r"(?im)^(\s*wrdata\s+)\S+", lambda m: m.group(1) + os.path.join(results, name + ".dat"), text)


def version():
    try:
        out = subprocess.run([NGSPICE, "--version"], capture_output=True, text=True, timeout=30).stdout
        m = re.search(r"ngspice-(\S+)", out)
        return m.group(1) if m else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def load_cases(source):
    """The cases of a TOML or JSON file, or of JSON on stdin ('-'); ValueError when malformed."""
    try:
        if source == "-":
            data = json.loads(sys.stdin.read())
        elif source.endswith(".toml"):
            with open(source, "rb") as f:
                data = tomllib.load(f)
        else:
            with open(source) as f:
                data = json.load(f)
    except (OSError, ValueError) as e:      # json.JSONDecodeError and tomllib.TOMLDecodeError are ValueErrors
        raise ValueError(f"cases {source}: {e}")
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("case"), list):
        raise ValueError(f"cases {source}: 'version = 1' and a list of [[case]] are required")
    names = set()
    for c in data["case"]:
        if not isinstance(c, dict) or set(c) - CASE_KEYS:
            raise ValueError(f"cases {source}: a case has only {sorted(CASE_KEYS)}")
        if not isinstance(c.get("name"), str) or not NAME_RE.fullmatch(c["name"]) or c["name"] in names:
            raise ValueError(f"cases {source}: every case needs a unique name ([A-Za-z0-9._-]+)")
        if not isinstance(c.get("netlist"), str) or not isinstance(c.get("params", {}), dict):
            raise ValueError(f"cases {source}: case {c['name']}: netlist (a path) and params (a table)")
        names.add(c["name"])
    return data["case"]


def cache_key(text):
    """sha256 of a rendered netlist and of every file its .include and .lib lines name."""
    h = hashlib.sha256(text.encode())
    for path in re.findall(r"(?im)^\.(?:include|lib)\s+(\S+)", text):
        h.update(b"\0" + path.encode() + b"\0")
        try:
            with open(path, "rb") as f:
                h.update(hashlib.sha256(f.read()).digest())
        except OSError:
            h.update(b"missing")
    return h.hexdigest()


def _read(path):
    """A regular file's text, or None (missing, or a link)."""
    if os.path.islink(path) or not os.path.isfile(path):
        return None
    with open(path) as f:
        return f.read()


def _write(path, text=None):
    """Create path afresh, never through a link; returns the open file when text is None."""
    if os.path.lexists(path):
        os.remove(path)
    f = os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o644), "w")
    if text is None:
        return f
    with f:
        f.write(text)


def safe_results(study):
    """results/ inside the study, created if missing; None when it is a link or resolves elsewhere."""
    results = os.path.join(study, "results")
    if os.path.islink(results):
        return None
    os.makedirs(results, exist_ok=True)
    real, base = os.path.realpath(results), os.path.realpath(study)
    return results if os.path.dirname(real) == base else None


def run_case(study, results, c, force, timeout):
    rel = lambda p: os.path.relpath(p, study)  # noqa: E731
    cir, dat, log, ok = (os.path.join(results, c["name"] + ext) for ext in (".cir", ".dat", ".log", ".ok"))
    res = {"name": c["name"], "netlist": c["netlist"], "params": c.get("params", {}),
           "cir": rel(cir), "dat": rel(dat), "log": rel(log)}
    try:
        with open(os.path.join(study, c["netlist"])) as f:
            text = render(f.read(), c.get("params", {}), study, results, c["name"])
    except (OSError, RenderError) as e:
        return dict(res, status="error", detail=str(e))
    key = cache_key(text)
    if not force and _read(ok) == key and os.path.isfile(dat) and not os.path.islink(dat):
        return dict(res, status="cached")
    for p in (ok, dat):
        if os.path.lexists(p):
            os.remove(p)
    _write(cir, text)
    t0 = time.monotonic()
    try:
        with _write(log) as out:
            p = subprocess.run([NGSPICE, "-b", cir], cwd=study, stdout=out, stderr=subprocess.STDOUT,
                               timeout=timeout)
        rc = p.returncode
    except subprocess.TimeoutExpired:
        return dict(res, status="error", detail=f"timeout after {timeout} s")
    except OSError as e:
        return dict(res, status="error", detail=str(e))
    res.update(exit=rc, seconds=round(time.monotonic() - t0, 2))
    if rc != 0 or os.path.islink(dat) or not os.path.isfile(dat) or os.path.getsize(dat) == 0:
        return dict(res, status="error", detail=f"ngspice exit {rc}" + ("" if os.path.isfile(dat) else ", no data file"))
    _write(ok, key)
    return dict(res, status="ran")


def batch_main(argv, tool, fail):
    opts = {"json": False, "force": False, "dry_run": False, "cases": None, "timeout": 1800}
    args, paths = list(argv), []
    while args:
        a = args.pop(0)
        if a == "--cases" and args:
            opts["cases"] = args.pop(0)
        elif a == "--timeout" and args and args[0].isdigit():
            opts["timeout"] = int(args.pop(0))
        elif a in ("--json", "--force"):
            opts[a[2:]] = True
        elif a == "--dry-run":
            opts["dry_run"] = True
        elif a.startswith("-"):
            paths = None
            break
        else:
            paths.append(a)
    if paths is None or len(paths) != 1 or not opts["cases"] or not os.path.isdir(paths[0]):
        return fail("input.invalid", "batch needs one study folder and --cases FILE|-",
                    "odw sim batch STUDY --cases FILE|- [--json] [--force] [--dry-run]", f"{tool} --help", 2)
    study = os.path.abspath(paths[0])
    try:
        cases = load_cases(opts["cases"])
    except ValueError as e:
        return fail("cases.invalid", str(e), "the cases format is in odw sim --help", f"{tool} --help", 2)
    if opts["dry_run"]:
        for c in cases:
            print(f"{tool}: would run {c['name']} ({c['netlist']})", file=sys.stderr)
        return 0
    results = safe_results(study)
    if results is None:
        return fail("results.unsafe", f"{study}/results is a link or resolves outside the study",
                    "batch writes only into a results/ folder of the study itself", f"rm {study}/results", 2)
    jobs = max(1, int(os.environ.get("JOBS", "2")))
    with cf.ThreadPoolExecutor(jobs) as ex:
        done = list(ex.map(lambda c: run_case(study, results, c, opts["force"], opts["timeout"]), cases))
    doc = {"schema": "opendap.sim-batch/v1", "study": study, "ngspice": version(),
           "counts": {s: sum(c["status"] == s for c in done) for s in ("ran", "cached", "error")}, "cases": done}
    if opts["json"]:
        print(json.dumps(doc, indent=2))
    else:
        for c in done:
            print(f"{c['name']}: {c['status']}" + (f" ({c['detail']})" if "detail" in c else ""))
        n = doc["counts"]
        print(f"\n{n['ran']} ran, {n['cached']} cached, {n['error']} errors — results: {os.path.relpath(results)}")
    return 1 if doc["counts"]["error"] else 0
