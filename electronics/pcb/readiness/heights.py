"""Part heights above the board from each footprint's 3D model (STEP), for the second-side mass bound.

A model's height is the largest z of its STEP points (millimetres, or inches converted), times the model's z scale,
plus its z offset; a model turned about x or y takes its largest extent. The models stand for the part's body as the
library draws it (often the nominal, not the maximum): the bound they feed multiplies them by a density well above a
plastic or ceramic body's, which covers that difference. Pure Python, standard library only.
"""
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "core", "kicad"))
from sexpr import kid, kids, parse, val  # noqa: E402

_POINT = re.compile(r"CARTESIAN_POINT\s*\(\s*'[^']*'\s*,\s*\(\s*([-+0-9.Ee]+)\s*,\s*([-+0-9.Ee]+)\s*,\s*"
                    r"([-+0-9.Ee]+)\s*\)")
_cache = {}


def step_extent(path):
    """(zmin, zmax, largest |x| or |y|) of a STEP file's points, mm; None when unreadable or empty."""
    if path in _cache:
        return _cache[path]
    res = None
    if path and os.path.isfile(path):
        with open(path, encoding="latin-1") as fh:
            text = fh.read()
        scale = 25.4 if "'INCH'" in text and "MILLI" not in text else 1.0
        zs, xy = [], 0.0
        for m in _POINT.finditer(text):
            x, y, z = (float(v) * scale for v in m.groups())
            zs.append(z)
            xy = max(xy, abs(x), abs(y))
        if zs:
            res = (min(zs), max(zs), xy)
    _cache[path] = res
    return res


def _xyz(model, name, default):
    n = kid(model, name)
    x = kid(n, "xyz") if n else None
    return tuple(float(v) for v in x[1:4]) if x else default


def model_heights(board, resolve):
    """{ref: {height, side, source}} for each footprint with a readable model; `resolve` expands a model path."""
    with open(board, encoding="utf-8") as fh:
        tree = parse(fh.read())
    out = {}
    for fp in kids(tree, "footprint"):
        ref = next((p[2] for p in kids(fp, "property") if p[1] == "Reference"), "")
        side = "back" if val(fp, "layer") == "B.Cu" else "front"
        best = None
        for m in kids(fp, "model"):
            if val(m, "hide") == "yes":
                continue
            ext = step_extent(resolve(m[1]))
            if ext is None:
                continue
            _, zmax, xy = ext
            rx, ry, _ = _xyz(m, "rotate", (0.0, 0.0, 0.0))
            if abs(rx) > 1 or abs(ry) > 1:
                h = max(zmax, xy)
            else:
                h = zmax * _xyz(m, "scale", (1.0, 1.0, 1.0))[2] + _xyz(m, "offset", (0.0, 0.0, 0.0))[2]
            best = h if best is None else max(best, h)
        if best is not None:
            out[ref] = {"height": round(best, 4), "side": side, "source": "3D model"}
    return out
