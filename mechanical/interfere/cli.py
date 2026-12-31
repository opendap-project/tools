"""Measure interference and clearance between STEP bodies (FreeCAD) as an evaluation matrix.

Usage:
    odw mech interfere SPEC.toml [--json] [--report FILE]

SPEC.toml is described in report.py. The bodies are read and measured with FreeCAD's headless interpreter
($FREECADCMD, default /Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd), one process at nice 10 and, on
macOS, at the background QoS (OpenCASCADE's booleans use every core). Only items whose bounding box meets a face of
the other body, or lies inside it, are measured. Prints the
matrix (fail, tight and allowed rows) as a Markdown table, or with --json the opendap.interfere-result/v1 document;
--report also writes the JSON to FILE.

Exit status: 0 no fail, 1 at least one fail, 2 usage or spec error, 3 FreeCAD missing or failed.
"""
import json
import os
import subprocess
import sys
import tempfile

import report

HERE = os.path.dirname(os.path.abspath(__file__))
FREECADCMD = os.environ.get("FREECADCMD", "/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd")


def low_priority():
    """OpenCASCADE's booleans run on every core: on a shared machine the worker runs at nice 10 and, on macOS, at the
    background QoS (taskpolicy -b), which keeps it on the efficiency cores."""
    cmd = ["nice", "-n", "10"]
    if sys.platform == "darwin" and os.path.exists("/usr/sbin/taskpolicy"):
        cmd = ["/usr/sbin/taskpolicy", "-b"] + cmd
    return cmd


def run_worker(job):
    if not (os.path.isfile(FREECADCMD) and os.access(FREECADCMD, os.X_OK)):
        sys.stderr.write("odw mech interfere: no freecadcmd at %s; set FREECADCMD\n" % FREECADCMD)
        return None
    with tempfile.TemporaryDirectory() as tmp:
        jp, op = os.path.join(tmp, "job.json"), os.path.join(tmp, "out.json")
        with open(jp, "w") as fh:
            json.dump(job, fh)
        env = dict(os.environ, ODW_INTERFERE_JOB=jp, ODW_INTERFERE_OUT=op)
        code = "exec(open(%r).read())" % os.path.join(HERE, "worker.py")
        r = subprocess.run(low_priority() + [FREECADCMD, "-c", code], capture_output=True, text=True, env=env)
        if r.returncode != 0 or not os.path.exists(op):
            sys.stderr.write(r.stdout[-2000:] + r.stderr[-2000:])
            sys.stderr.write("odw mech interfere: the FreeCAD worker failed\n")
            return None
        with open(op) as fh:
            return json.load(fh)


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    if argv[0] != "interfere":
        sys.stderr.write("odw mech: unknown command %r (interfere)\n" % argv[0])
        return 2
    args = argv[1:]
    as_json = "--json" in args
    out = None
    if "--report" in args:
        i = args.index("--report")
        if i + 1 >= len(args):
            sys.stderr.write("odw mech interfere: --report needs a FILE\n")
            return 2
        out = args[i + 1]
        del args[i:i + 2]
    args = [a for a in args if a != "--json"]
    if len(args) != 1:
        sys.stderr.write("usage: odw mech interfere SPEC.toml [--json] [--report FILE]\n")
        return 2
    try:
        job = report.load_spec(args[0])
    except (OSError, report.SpecError, KeyError) as e:
        sys.stderr.write("odw mech interfere: %s\n" % e)
        return 2
    for b in job["bodies"].values():
        if not os.path.isfile(b["step"]):
            sys.stderr.write("odw mech interfere: no STEP at %s\n" % b["step"])
            return 2
    measured = run_worker(job)
    if measured is None:
        return 3
    res = report.result(job, report.verdicts(job, measured["measured"]), measured["items"])
    if out:
        with open(out, "w") as fh:
            fh.write(report.dumps(res))
    sys.stdout.write(report.dumps(res) if as_json else report.markdown(res))
    return 1 if res["fail"] else 0
