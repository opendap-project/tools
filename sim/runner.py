"""odw sim's runner: run one check (a netlist through ngspice, or a command) in its study folder and judge its value.

Identical runs execute once and share their output. Standard library only (Python 3.11 or later).
"""
import concurrent.futures as cf
import hashlib
import math
import os
import re
import subprocess
import threading
import time

import ngspice
from study import ConfigError, model_state

NGSPICE = ngspice.NGSPICE
NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"


# ---------------------------------------------------------------- running


def render_netlist(text, params):
    try:
        return ngspice.apply_params(text, params)
    except ngspice.RenderError as e:
        raise ConfigError(str(e))


def values_of(check, out):
    if "measure" in check:
        pat = re.compile(r"(?im)^\s*" + re.escape(check["measure"]) + r"\s*=\s*(" + NUMBER + ")")
    else:
        pat = re.compile(check["pattern"], re.M)
    vals = []
    for mm in pat.finditer(out):
        try:
            vals.append(float(mm.group(1)))
        except (TypeError, ValueError):
            pass
    return vals


def within(c, v):
    return not math.isnan(v) and ("min" not in c or v >= c["min"]) and ("max" not in c or v <= c["max"])


RUNS, RUNS_LOCK = {}, threading.Lock()


def execute(key, timeout):
    """Run one netlist or command in its study folder: (exit code, output), or (None, error)."""
    d, kind, what = key
    tmp = None
    try:
        if kind == "netlist":
            tmp = os.path.join(d, f".odw-sim-{hashlib.sha256(what.encode()).hexdigest()[:12]}.cir")
            with open(tmp, "w") as f:
                f.write(what)
            argv = [NGSPICE, "-b", os.path.basename(tmp)]
        else:
            argv = list(what)
        p = subprocess.run(argv, cwd=d, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout + "\n" + p.stderr
    except subprocess.TimeoutExpired:
        return None, f"timeout after {timeout} s"
    except OSError as e:
        return None, str(e)
    finally:
        if tmp and os.path.exists(tmp):
            os.remove(tmp)


def shared_run(key, timeout):
    """Identical runs (same netlist text, or same command, in the same study) execute once; the
    checks that read them share the output, so a command never races with itself."""
    with RUNS_LOCK:
        fut = RUNS.get(key)
        owner = fut is None
        if owner:
            fut = RUNS[key] = cf.Future()
    if owner:
        fut.set_result(execute(key, timeout))
    return fut.result()


def run_check(c, models):
    res = {k: c[k] for k in ("study", "id", "description", "netlist", "command", "params", "measure",
                             "pattern", "reduce", "min", "max", "unit", "source", "models") if k in c}
    for mid in c.get("models", []):
        state = model_state(c["dir"], models[mid])
        if state != "ok":
            return dict(res, status="blocked", detail=f"model {mid}: {state}")
    t0 = time.monotonic()
    try:
        if "netlist" in c:
            with open(os.path.join(c["dir"], c["netlist"])) as f:
                text = render_netlist(f.read(), c.get("params", {}))
            key = (c["dir"], "netlist", text)
        else:
            key = (c["dir"], "command", tuple(c["command"]))
    except (OSError, ConfigError) as e:
        return dict(res, status="error", detail=str(e))
    rc, out = shared_run(key, c.get("timeout", 1800))
    if rc is None:
        return dict(res, status="error", detail=out)
    res["seconds"] = round(time.monotonic() - t0, 2)
    vals = values_of(c, out)
    if not vals:
        tail = "\n".join(out.strip().splitlines()[-8:])
        return dict(res, status="error", detail=f"no value found (exit {rc}); output ends:\n{tail}")
    how = c.get("reduce", "first")
    if how == "all":
        res["values"] = vals
        bad = [v for v in vals if not within(c, v)]
        res["value"] = bad[0] if bad else (min(vals) if "min" in c and "max" not in c else max(vals))
        res["status"] = "fail" if bad else "pass"
    else:
        v = {"first": vals[0], "last": vals[-1], "min": min(vals), "max": max(vals)}[how]
        res["value"] = v
        res["status"] = "pass" if within(c, v) else "fail"
    return res
