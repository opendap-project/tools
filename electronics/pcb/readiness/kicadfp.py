"""The KiCad side of the assembly readiness check: a board's placed footprints, its footprint library table, and the
geometry of a library footprint (pads, pin 1, body centre) in its own front-view frame.

Pure Python over core's S-expression model (core/kicad/sexpr.py); no KiCad needed. Coordinates are millimetres,
+y down, as KiCad writes them.
"""
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "core", "kicad"))
from sexpr import kid, kids, parse, val  # noqa: E402

# KiCad's own path variables, resolved from the installed application when the environment does not set them.
KICAD_APP = os.environ.get("KICAD_APP", "/Applications/KiCad/KiCad.app")
STOCK = {
    "KICAD10_FOOTPRINT_DIR": os.path.join(KICAD_APP, "Contents", "SharedSupport", "footprints"),
    "KICAD10_3DMODEL_DIR": os.path.join(KICAD_APP, "Contents", "SharedSupport", "3dmodels"),
}
_VAR = re.compile(r"\$\{([A-Za-z0-9_]+)\}")


def expand(path, env):
    """`path` with ${VAR} replaced from `env`, then the process environment, then KiCad's stock folders; None when a
    variable is unknown."""
    missing = []

    def sub(m):
        v = env.get(m[1]) or os.environ.get(m[1]) or STOCK.get(m[1])
        if v is None:
            missing.append(m[1])
            return ""
        return v
    out = _VAR.sub(sub, path)
    return None if missing else out


def _prop(fp, name):
    for p in kids(fp, "property"):
        if len(p) > 2 and p[1] == name:
            return p[2]
    return ""


def board_footprints(path):
    """Every footprint of a .kicad_pcb: ref, lib, name, value, mpn, manufacturer, datasheet, side, x, y, rot, attrs,
    models."""
    with open(path, encoding="utf-8") as fh:
        tree = parse(fh.read())
    out = []
    for fp in kids(tree, "footprint"):
        lib, _, name = fp[1].partition(":")
        at = kid(fp, "at") or ["at", "0", "0"]
        attr = kid(fp, "attr") or ["attr"]
        out.append({
            "ref": _prop(fp, "Reference"), "lib": lib, "name": name, "value": _prop(fp, "Value"),
            "mpn": _prop(fp, "MPN").strip(), "manufacturer": _prop(fp, "Manufacturer").strip(),
            "datasheet": _prop(fp, "Datasheet").strip(),
            "side": "B" if val(fp, "layer") == "B.Cu" else "F",
            "x": float(at[1]), "y": float(at[2]), "rot": float(at[3]) if len(at) > 3 else 0.0,
            "attrs": set(a for a in attr[1:] if isinstance(a, str)),
            "models": [m[1] for m in kids(fp, "model") if val(m, "hide") != "yes"],
        })
    return out


def lib_table(path):
    """fp-lib-table: nickname -> uri (unexpanded)."""
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        tree = parse(fh.read())
    return {val(lib, "name"): val(lib, "uri") for lib in kids(tree, "lib")}


def _points(item):
    pts = []
    for key in ("start", "end", "center", "mid"):
        n = kid(item, key)
        if n:
            pts.append((float(n[1]), float(n[2])))
    pl = kid(item, "pts")
    if pl:
        pts += [(float(p[1]), float(p[2])) for p in kids(pl, "xy")]
    if item[0] == "fp_circle" and kid(item, "center") and kid(item, "end"):
        (cx, cy), (ex, ey) = (float(kid(item, "center")[1]), float(kid(item, "center")[2])), (float(kid(item, "end")[1]), float(kid(item, "end")[2]))
        r = ((ex - cx) ** 2 + (ey - cy) ** 2) ** 0.5
        pts += [(cx - r, cy - r), (cx + r, cy + r)]
    return pts


def _bbox(pts):
    if not pts:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return [min(xs), min(ys), max(xs), max(ys)]


def footprint_geometry(text):
    """A library footprint's pads (number, type, shape, x, y, w, h), its pad box, its body box (F.Fab, else F.CrtYd, else the
    pads) and where that box came from."""
    tree = parse(text)
    pads = []
    for p in kids(tree, "pad"):
        at, size = kid(p, "at"), kid(p, "size")
        x, y = float(at[1]), float(at[2])
        rot = float(at[3]) if len(at) > 3 else 0.0
        w, h = (float(size[1]), float(size[2])) if size else (0.0, 0.0)
        if round(rot) % 180 == 90:
            w, h = h, w
        pads.append({"number": p[1], "type": p[2], "shape": p[3] if len(p) > 3 and isinstance(p[3], str) else "", "x": x, "y": y, "w": w, "h": h})
    pad_box = _bbox([(q["x"] - q["w"] / 2, q["y"] - q["h"] / 2) for q in pads] + [(q["x"] + q["w"] / 2, q["y"] + q["h"] / 2) for q in pads])
    layers = {"F.Fab": [], "F.CrtYd": []}
    for item in tree[1:]:
        if isinstance(item, list) and item and item[0] in ("fp_line", "fp_rect", "fp_poly", "fp_circle", "fp_arc"):
            layer = val(item, "layer")
            if layer in layers:
                layers[layer] += _points(item)
    for layer in ("F.Fab", "F.CrtYd"):
        box = _bbox(layers[layer])
        if box:
            return {"pads": pads, "pad_box": pad_box, "body": box, "body_from": layer}
    return {"pads": pads, "pad_box": pad_box, "body": pad_box, "body_from": "pads"}
