"""odw stackup's model: the layer stack (load, layers, thickness, the stack report) and its cross-sections
(the field solver's geometry and impedance). Format and method: docs/specs/stackup-method.md."""
from __future__ import annotations

import math
import os
import sys
import tomllib
from dataclasses import dataclass

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

try:  # numpy, scipy and scikit-fem: tools/stackup's own environment (uv run, as odw stackup runs it)
    import analytic  # noqa: E402
    import fieldsolver as fs  # noqa: E402
    MISSING = None
except ImportError as e:  # elsewhere --help and usage errors still work; a command says what to run
    analytic = fs = None
    MISSING = e


COUPLING_KEYS = {"name", "layers", "reference", "width_um", "offset_um", "classes", "notes"}
CLASS_KEYS = {"name", "type", "target_ohm", "tolerance_pct", "design_window_pct", "layer",
              "reference", "width_um", "gap_um", "solve", "coplanar_gap_um", "z_ohm",
              "constraints", "notes", "cutout_um", "min_width_um", "max_width_um", "role", "netclasses"}
LAYER_KEYS = {"name", "type", "thickness_um", "role", "material", "er", "df", "base_um",
              "notes", "fills"}
# Format v2 (flex, RFC 0023): the layer types and keys it adds. A coverlay is pressed (it fills the gaps
# between the traces below it), an adhesive is a dielectric, a shield (EMI film) is a conductor that can be
# a reference, a stiffener and any layer with region_only sit outside the main stack, in [[region]]s.
TYPES = {1: ("copper", "dielectric", "mask"),
         2: ("copper", "dielectric", "mask", "coverlay", "adhesive", "shield", "stiffener")}
V2_KEYS = {"hatch_pitch_um", "hatch_line_um", "region_only"}
NORMAL = {"adhesive": "dielectric", "coverlay": "mask", "shield": "copper", "stiffener": "dielectric"}
REGION_KEYS = {"name", "layers", "min_mm", "max_mm", "tolerance_mm", "source", "notes"}


class StackupError(Exception):
    pass


# ---------------------------------------------------------------- stack model

@dataclass
class Layer:
    name: str
    type: str          # copper | dielectric | mask
    t: float           # µm
    er: float = 1.0
    role: str = ""
    material: str = ""
    fills: str = ""    # for a copper layer: "above" or "below", the dielectric pressed around its traces
    kind: str = ""     # the type as written (v2: coverlay, adhesive, shield, stiffener); type is the model's
    base: float = 0.0  # base copper, µm (conductor sizing); 0: use t
    hatch: tuple | None = None   # (pitch, line) µm of a hatched reference plane
    z_top: float = 0.0
    z_bot: float = 0.0


def load(path):
    try:
        with open(path, "rb") as f:
            doc = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise StackupError(f"{path}: {e}")
    version = doc.get("version")
    if version not in TYPES:
        raise StackupError(f"{path}: version = 1 or 2 expected")
    if "layer" not in doc and "zone" in doc:
        raise StackupError(f"{path}: an explore file: use `odw stackup explore`")
    layers, extra = [], []
    for i, d in enumerate(doc.get("layer", [])):
        unknown = set(d) - LAYER_KEYS - (V2_KEYS if version == 2 else set())
        if unknown:
            raise StackupError(f"layer {i}: unknown keys {sorted(unknown)}")
        kind = d.get("type")
        if kind not in TYPES[version]:
            raise StackupError(f"layer {i}: type must be one of {', '.join(TYPES[version])}")
        L = Layer(name=d.get("name", f"#{i}"), type=NORMAL.get(kind, kind), t=float(d["thickness_um"]),
                  er=float(d.get("er", 1.0)), role=d.get("role", ""), material=d.get("material", ""),
                  fills=d.get("fills", ""), kind=kind, base=float(d.get("base_um", 0.0)))
        if "hatch_pitch_um" in d or "hatch_line_um" in d:
            p, w = float(d.get("hatch_pitch_um", 0)), float(d.get("hatch_line_um", 0))
            if kind != "copper" or not 0 < w < p:
                raise StackupError(f"layer {L.name}: a hatch needs a copper layer and 0 < hatch_line_um < hatch_pitch_um")
            L.hatch = (p, w)
        (extra if d.get("region_only", kind == "stiffener") else layers).append(L)
    doc["_region_layers"] = extra
    if not layers:
        raise StackupError(f"{path}: no [[layer]]")
    z = 0.0
    for L in layers:              # z grows downward from the top surface
        L.z_top, L.z_bot = z, z + L.t
        z += L.t
    names = {L.name for L in layers + extra}
    for r in doc.get("region", []):
        unknown = set(r) - REGION_KEYS
        if unknown:
            raise StackupError(f"region {r.get('name')}: unknown keys {sorted(unknown)}")
        missing = [n for n in r.get("layers", []) if n not in names]
        if missing or not r.get("layers"):
            raise StackupError(f"region {r.get('name')}: no layers, or unknown layers {missing}")
    for c in doc.get("class", []):
        unknown = set(c) - CLASS_KEYS
        if unknown:
            raise StackupError(f"class {c.get('name')}: unknown keys {sorted(unknown)}")
    return doc, layers


def copper(layers, name):
    for i, L in enumerate(layers):
        if L.name == name and L.type == "copper":
            return i, L
    raise StackupError(f"no copper layer {name!r}")


def finished_thickness(layers):
    return sum(L.t for L in layers)


def laminate_thickness(layers):
    return sum(L.t for L in layers if L.type != "mask")


def stack_report(doc, layers):
    rows = [{"name": L.name, "type": L.kind or L.type, "role": L.role, "material": L.material,
             "thickness_um": L.t, "er": L.er if L.type != "copper" else None,
             "z_top_um": round(L.z_top, 2)} for L in layers]
    checks = []
    for d in doc.get("distance", []):
        _, a = copper(layers, d["from"])
        _, b = copper(layers, d["to"])
        upper, lower = (a, b) if a.z_top < b.z_top else (b, a)
        dist = lower.z_top - upper.z_bot    # copper surface to copper surface
        ok = bool(d.get("min_um", -math.inf) <= dist <= d.get("max_um", math.inf))
        checks.append({"check": f"{d['from']} to {d['to']}", "value_um": round(dist, 1),
                       "min_um": d.get("min_um"), "max_um": d.get("max_um"),
                       "source": d.get("source", ""), "ok": ok})
    th = doc.get("thickness", {})
    fin = finished_thickness(layers) / 1000
    lam = laminate_thickness(layers) / 1000
    tol = th.get("tolerance_mm", 0.0)
    if "max_mm" in th or "min_mm" in th:
        # The nominal must reach the minimum; the nominal plus the fab tolerance must stay
        # within the maximum (a z budget is a ceiling, the minimum a design target).
        lo, hi = fin - tol, fin + tol
        ok = bool(th.get("min_mm", -math.inf) <= fin and hi <= th.get("max_mm", math.inf))
        checks.append({"check": "finished thickness (nominal >= min, nominal + tolerance <= max)",
                       "value_mm": round(fin, 3),
                       "range_mm": [round(lo, 3), round(hi, 3)], "min_mm": th.get("min_mm"),
                       "max_mm": th.get("max_mm"), "source": th.get("source", ""), "ok": ok})
    regions = []
    by_name = {L.name: L for L in layers + doc.get("_region_layers", [])}
    for r in doc.get("region", []):
        t = sum(by_name[n].t for n in r["layers"]) / 1000
        regions.append({"name": r["name"], "layers": r["layers"], "thickness_mm": round(t, 4)})
        if "max_mm" in r or "min_mm" in r:
            tol = r.get("tolerance_mm", 0.0)
            ok = bool(r.get("min_mm", -math.inf) <= t and t + tol <= r.get("max_mm", math.inf))
            checks.append({"check": f"region {r['name']} thickness (nominal >= min, nominal + tolerance <= max)",
                           "value_mm": round(t, 3), "range_mm": [round(t - tol, 3), round(t + tol, 3)],
                           "min_mm": r.get("min_mm"), "max_mm": r.get("max_mm"),
                           "source": r.get("source", ""), "ok": ok})
    return {"layers": rows, "laminate_mm": round(lam, 4), "finished_mm": round(fin, 4),
            "regions": regions, "checks": checks, "ok": all(c["ok"] for c in checks)}


# ---------------------------------------------------------------- cross-sections

@dataclass
class Geometry:
    width: float          # drawn (bottom) width, µm
    gap: float | None     # drawn edge-to-edge gap of a pair, µm
    scale_h: float = 1.0  # dielectric thickness factor (tolerance corners)
    scale_er: float = 1.0
    scale_t: float = 1.0
    dwidth: float = 0.0   # added to the width (tolerance corners), µm
    recede: float = 0.0   # every conductor surface moved inward by this, µm (Wheeler's rule, conductor loss)
    hatch_offset: float = 0.0   # a hatched reference: centre of a hatch line from the line's centre, µm


def is_dielectric(L):
    """A dielectric band of the cross-section: a dielectric (v2 adhesive included) or a mask (v2 coverlay). A
    coverlay between a line and a reference above it (an EMI film) is solid dielectric there, never a cut-out."""
    return L.type in ("dielectric", "mask")


def _er_of_cut(layers, i):
    """A copper layer cut out under the line is filled by the dielectrics around it."""
    ers = [layers[j].er for j in (i - 1, i + 1)
           if 0 <= j < len(layers) and is_dielectric(layers[j])]
    return sum(ers) / len(ers) if ers else 1.0


def build(doc, layers, cls, g: Geometry):
    """CrossSection for a class: the line's layer, its reference plane(s), what lies between."""
    i_sig, sig = copper(layers, cls["layer"])
    refs = [copper(layers, r) for r in cls["reference"]]
    above = [(i, L) for i, L in refs if i < i_sig]
    below = [(i, L) for i, L in refs if i > i_sig]
    if len(above) > 1 or len(below) > 1 or not (above or below):
        raise StackupError(f"{cls['name']}: reference must be one plane on each side at most")
    if above and not below:
        # A line referenced only from above (bottom side): solve the mirrored stack.
        mirrored = []
        for L in reversed(layers):
            m = Layer(**{**L.__dict__})
            m.fills = {"above": "below", "below": "above"}.get(L.fills, L.fills)
            mirrored.append(m)
        return build(doc, mirrored, cls, g)
    etch = doc.get("etch", {})
    outer = i_sig in (_first_copper(layers), _last_copper(layers))
    reduction = etch.get("outer_reduction_um" if outer else "inner_reduction_um", 0.0)
    d = g.recede
    w_mean = g.width + g.dwidth - reduction / 2 - 2 * d   # trapezoid -> mean width
    gap_mean = None if g.gap is None else g.gap - g.dwidth + reduction / 2 + 2 * d

    # Vertical extent: from the lower reference plane's top surface (y = 0) upward.
    i_lo = below[0][0]
    i_hi = above[0][0] if above else None
    hatched = [i for i in (i_lo, i_hi) if i is not None and layers[i].hatch]
    if hatched and d:
        raise StackupError(f"{cls['name']}: conductor loss over a hatched reference is not modelled")
    bands = _bands(layers, sig, i_sig, i_lo, i_hi, g)
    cs, h_ref, xs = _domain(bands, w_mean, gap_mean)
    _conductors(cs, cls, bands, xs, g)
    if i_lo in hatched:
        _hatch(cs, layers, i_lo, range(i_lo + 1, len(layers)), -1, 0.0, g)
    if i_hi in hatched:
        _hatch(cs, layers, i_hi, range(i_hi - 1, -1, -1), +1, bands["y_top"], g)
    return cs, h_ref


def _bands(layers, sig, i_sig, i_lo, i_hi, g):
    """The horizontal dielectric bands from the lower plane up (y upward): the layers between the plane and the
    line, the line's own band, then up to the upper plane, or the mask of an outer layer. Returns the bands (y0,
    y1, er), the copper layers cut out under the line, the line's band, the top of the domain and the mask."""
    d = g.recede
    t_sig = sig.t * g.scale_t
    boxes = []   # (y0, y1, er) bands, y upward
    y = 0.0
    if d:        # the lower plane's surface recedes into it: a band of the dielectric above it
        boxes.append((0.0, d, layers[i_lo - 1].er if is_dielectric(layers[i_lo - 1]) else _er_of_cut(layers, i_lo - 1)))
        y = d
    cut_bands = []   # copper layers between the line and its plane, cut out under the line
    for j in range(i_lo - 1, i_sig, -1):
        L = layers[j]
        h = L.t * (g.scale_h if is_dielectric(L) else g.scale_t)
        er = L.er if is_dielectric(L) else _er_of_cut(layers, j)
        boxes.append((y, y + h, er * g.scale_er))
        if L.type == "copper":
            cut_bands.append((y, y + h))
        y += h
    y_sig0 = y
    y_sig1 = y + t_sig
    # dielectric pressed around the traces
    fill = sig.fills or ("above" if i_hi is not None else "")
    j_fill = i_sig - 1 if fill == "above" else i_sig + 1
    fill_er = layers[j_fill].er if 0 <= j_fill < len(layers) and layers[j_fill].type in ("dielectric", "mask") else 1.0
    if i_hi is None:
        fill_er = 1.0                    # outer layer: air, the mask is added below
    boxes.append((y_sig0, y_sig1, fill_er * (g.scale_er if fill_er > 1 else 1)))
    y = y_sig1
    mask = None
    if i_hi is not None:
        for j in range(i_sig - 1, i_hi, -1):
            L = layers[j]
            h = L.t * (g.scale_h if is_dielectric(L) else g.scale_t)
            er = L.er if is_dielectric(L) else _er_of_cut(layers, j)
            boxes.append((y, y + h, er * g.scale_er))
            y += h
        if d:
            boxes.append((y, y + d, boxes[-1][2]))
            y += d
        y_top = y
    else:
        # outer layer: the mask (if any) is the layer above the copper
        if i_sig - 1 >= 0 and layers[i_sig - 1].type == "mask":
            mask = layers[i_sig - 1]
        y_top = None
    return {"boxes": boxes, "cut": cut_bands, "y_sig0": y_sig0, "y_sig1": y_sig1, "y_top": y_top,
            "top_ground": i_hi is not None, "mask": mask}


def _domain(bands, w_mean, gap_mean):
    """The cross-section's domain and its dielectric bands, and the traces' x extents: (cs, h_ref, xs)."""
    y_sig0, y_top = bands["y_sig0"], bands["y_top"]
    h_ref = y_sig0                                   # line to its lower plane
    if bands["top_ground"]:
        width = max(40 * (y_top), 20 * (w_mean * 2 + (gap_mean or 0)))
        cs = fs.CrossSection(width_um=width, y_min=0.0, y_max=y_top, top_ground=True)
    else:
        width = max(60 * h_ref, 20 * (w_mean * 2 + (gap_mean or 0)))
        cs = fs.CrossSection(width_um=width, y_min=0.0, y_max=width / 2, top_ground=False)
    W = cs.width_um / 2
    for y0, y1, er in bands["boxes"]:
        if y1 > y0:
            cs.dielectrics.append((fs.Box(-W, W, y0, y1), er))
    if gap_mean is None:
        xs = [(-w_mean / 2, w_mean / 2)]
    else:
        xs = [(-gap_mean / 2 - w_mean, -gap_mean / 2), (gap_mean / 2, gap_mean / 2 + w_mean)]
    return cs, h_ref, xs


def _conductors(cs, cls, bands, xs, g):
    """The mask over an outer line, the traces, the ground copper beside a cut-out and the coplanar ground."""
    d = g.recede
    W = cs.width_um / 2
    y_sig0, y_sig1, mask = bands["y_sig0"], bands["y_sig1"], bands["mask"]
    if mask is not None:
        tm = mask.t
        er_m = mask.er * g.scale_er
        if mask.kind == "coverlay":
            # pressed: the coverlay's adhesive fills the gaps between the traces, and it lies tm over them
            cs.dielectrics.append((fs.Box(-W, W, y_sig0, y_sig1 + tm), er_m))
        else:
            cs.dielectrics.append((fs.Box(-W, W, y_sig0, y_sig0 + tm), er_m))
            for x0, x1 in xs:
                cs.dielectrics.append((fs.Box(x0 - tm, x1 + tm, y_sig0, y_sig1 + tm), er_m))
    for x0, x1 in xs:
        cs.signals.append(fs.Box(x0, x1, y_sig0 + d, y_sig1 - d))
    cut = cls.get("cutout_um")
    if cut:
        # the cut-out is `cut` wide, centred on the line; the layer is ground copper outside it
        for y0, y1 in bands["cut"]:
            cs.grounds.append(fs.Box(-W, -cut / 2 - d, y0 + d, y1 - d))
            cs.grounds.append(fs.Box(cut / 2 + d, W, y0 + d, y1 - d))
    cpg = cls.get("coplanar_gap_um")
    if cpg:
        xmin = min(x for x, _ in xs) - cpg - d
        xmax = max(x for _, x in xs) + cpg + d
        cs.grounds.append(fs.Box(-W, xmin, y_sig0 + d, y_sig1 - d))
        cs.grounds.append(fs.Box(xmax, W, y_sig0 + d, y_sig1 - d))


def _hatch(cs, layers, i_ref, outward, sign, y_face, g):
    """Replace a solid reference plane by a hatch. Model (docs/specs/stackup-method.md, hatched planes): the
    hatch is drawn as strips parallel to the line, `line` wide at `pitch`, one strip centred `hatch_offset`
    from the line's centre; the layers beyond the plane and air close the domain."""
    pitch, line = layers[i_ref].hatch
    W = cs.width_um / 2
    t_ref = layers[i_ref].t
    y = y_face
    bands = [(t_ref, _er_of_cut(layers, i_ref))] + [(layers[j].t, layers[j].er if layers[j].type != "copper"
                                                     else _er_of_cut(layers, j)) for j in outward]
    for t, er in bands:
        y0, y1 = sorted((y, y + sign * t))
        cs.dielectrics.append((fs.Box(-W, W, y0, y1), er))
        y += sign * t
    y0, y1 = sorted((y_face, y_face + sign * t_ref))
    k = math.ceil((W + pitch) / pitch)
    for n in range(-k, k + 1):
        x = g.hatch_offset + n * pitch
        x0, x1 = max(-W, x - line / 2), min(W, x + line / 2)
        if x1 > x0:
            cs.grounds.append(fs.Box(x0, x1, y0, y1))
    reach = abs(y - y_face) + W / 2
    if sign < 0:
        cs.bottom_ground, cs.y_min = False, y_face - reach
    else:
        cs.top_ground, cs.y_max = False, y_face + reach


def _first_copper(layers):
    return next(i for i, L in enumerate(layers) if L.type == "copper" and L.kind != "shield")


def _last_copper(layers):
    return max(i for i, L in enumerate(layers) if L.type == "copper" and L.kind != "shield")


def impedance(doc, layers, cls, g: Geometry, draft=False):
    """Z of the class at geometry g. `draft` uses a coarser mesh (about 0.3 % low) for searches."""
    refs = [copper(layers, n)[1] for n in cls["reference"]]
    hatch = next((L.hatch for L in refs if L.hatch), None)
    offsets = [g.hatch_offset] if not hatch or g.hatch_offset else [0.0, hatch[0] / 2]
    zs = []
    for off in offsets:      # a hatched reference: over a hatch line and over a gap; the mean is the nominal
        cs, _ = build(doc, layers, cls, Geometry(**{**g.__dict__, "hatch_offset": off}))
        r = fs.solve(cs, fine=1.0, coarse=10.0) if draft else fs.solve(cs)
        zs.append(r.zdiff if cls["type"] == "diff" else r.z0)
    r.z_range = (min(zs), max(zs))
    return sum(zs) / len(zs), r
