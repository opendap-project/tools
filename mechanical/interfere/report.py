"""odw mech interfere: the spec and the evaluation matrix, plain Python (the geometry is worker.py's, under FreeCAD).

A spec (TOML, opendap.interfere-spec/v1) names the bodies and the pairs to measure:

    schema = "opendap.interfere-spec/v1"
    [[body]]
    name = "case"                 # unique
    step = "case/export/core.step"  # relative to the spec file
    translate = [0, 0, 0]         # mm, applied to the whole STEP (default 0)
    split = false                 # true: each solid of the STEP is an item (an assembly's parts); false: one item
    [[pair]]
    a = "case"
    b = "board"
    clearance_mm = 0.2            # items closer than this are "tight" (default 0: no distance pass)
    [[allow]]                     # optional: contacts by design
    pair = "case/board"
    within = [x0, y0, z0, x1, y1, z1]   # a b item whose bounding box lies inside this box
    reason = "boss under the board"

Each row of the matrix: pair, a item, b item (index and bounding box), common volume (mm³), distance (mm, when a
clearance is asked), verdict ("fail": common volume above min_volume_mm3; "tight": closer than the clearance;
"allowed": a fail or tight row inside an allow box; "pass" rows are not listed) and reason.
"""
import json
import os

SCHEMA = "opendap.interfere-spec/v1"
RESULT = "opendap.interfere-result/v1"
MIN_VOLUME = 0.001     # mm³: below this a common volume is a touch (faces in contact), not an interference


class SpecError(ValueError):
    pass


def load_spec(path):
    try:
        import tomllib
    except ImportError:  # pragma: no cover
        import tomli as tomllib
    with open(path, "rb") as fh:
        spec = tomllib.load(fh)
    return resolve(spec, os.path.dirname(os.path.abspath(path)))


def resolve(spec, base):
    if spec.get("schema") != SCHEMA:
        raise SpecError("schema must be %s" % SCHEMA)
    bodies = {}
    for b in spec.get("body", []):
        name = b.get("name")
        if not name or name in bodies:
            raise SpecError("each body needs a unique name: %r" % name)
        t = b.get("translate", [0.0, 0.0, 0.0])
        if len(t) != 3:
            raise SpecError("%s: translate takes three numbers" % name)
        bodies[name] = {"name": name, "step": os.path.join(base, b["step"]), "translate": [float(v) for v in t],
                        "split": bool(b.get("split", False))}
    pairs = []
    for p in spec.get("pair", []):
        for k in ("a", "b"):
            if p.get(k) not in bodies:
                raise SpecError("pair %s: no body %r" % (k, p.get(k)))
        pairs.append({"a": p["a"], "b": p["b"], "clearance_mm": float(p.get("clearance_mm", 0.0))})
    if not pairs:
        raise SpecError("no pair to measure")
    allows = []
    for a in spec.get("allow", []):
        if len(a.get("within", [])) != 6:
            raise SpecError("allow: within takes six numbers")
        allows.append({"pair": a["pair"], "within": [float(v) for v in a["within"]], "reason": a.get("reason", "")})
    return {"bodies": bodies, "pairs": pairs, "allows": allows,
            "min_volume_mm3": float(spec.get("min_volume_mm3", MIN_VOLUME))}


def _inside(bb, box):
    return all(box[i] - 1e-6 <= bb[i] for i in range(3)) and all(bb[i] <= box[i] + 1e-6 for i in range(3, 6))


def verdicts(job, measured):
    """measured: [{pair, a, b, volume_mm3, distance_mm}] from the worker, every overlapping or near item pair.
    Returns the listed rows (fail, tight, allowed), sorted."""
    rows = []
    for m in measured:
        pair = next(p for p in job["pairs"] if "%s/%s" % (p["a"], p["b"]) == m["pair"])
        v = m["volume_mm3"]
        d = m.get("distance_mm")
        if v > job["min_volume_mm3"]:
            verdict, why = "fail", "common volume %.3f mm³" % v
        elif pair["clearance_mm"] > 0 and d is not None and d < pair["clearance_mm"]:
            verdict, why = "tight", "%.3f mm apart, under %.3f mm" % (d, pair["clearance_mm"])
        else:
            continue
        for a in job["allows"]:
            if a["pair"] == m["pair"] and _inside(m["b"]["bbox"], a["within"]):
                verdict, why = "allowed", "%s (%s)" % (a["reason"], why)
                break
        rows.append({"pair": m["pair"], "a": m["a"], "b": m["b"], "volume_mm3": round(v, 3),
                     "distance_mm": None if d is None else round(d, 3), "verdict": verdict, "reason": why})
    rows.sort(key=lambda r: (r["pair"], r["verdict"], r["a"]["index"], r["b"]["index"]))
    return rows


def result(job, rows, counts):
    return {"schema": RESULT, "pairs": ["%s/%s" % (p["a"], p["b"]) for p in job["pairs"]], "items": counts,
            "rows": rows, "fail": sum(r["verdict"] == "fail" for r in rows),
            "tight": sum(r["verdict"] == "tight" for r in rows)}


def markdown(res):
    out = ["| Pair | A | B | B box (mm) | Volume (mm³) | Distance (mm) | Verdict | Why |", "|---|---|---|---|---|---|---|---|"]
    for r in res["rows"]:
        bb = ", ".join("%.2f" % v for v in r["b"]["bbox"])
        d = "" if r["distance_mm"] is None else "%.3f" % r["distance_mm"]
        out.append("| %s | %d | %d | %s | %.3f | %s | %s | %s |" % (r["pair"], r["a"]["index"], r["b"]["index"], bb,
                                                                    r["volume_mm3"], d, r["verdict"], r["reason"]))
    out.append("")
    out.append("%d fail, %d tight; items: %s" % (res["fail"], res["tight"],
                                               ", ".join("%s %d" % kv for kv in sorted(res["items"].items()))))
    return "\n".join(out) + "\n"


def dumps(res):
    return json.dumps(res, indent=1, sort_keys=True) + "\n"
