"""Rewrite a KiCad-exported Specctra DSN for one routing stage of a route profile (Python 3.9, standard library).

KiCad's export carries one through via, its net classes' single width and no planes. The rewrite gives the
autorouter what the profile says: only the signal layers route (the others become power layers), the profile's
via padstacks (blind spans included), each class's layers, widest width, clearance and vias, the planes over the
board outline, the keep-outs, only the stage's nets, and the copper of earlier stages as protected wiring.
DSN coordinates are µm with y up (KiCad's y negated); the profile and route data use KiCad mm.
"""

# SPDX-FileCopyrightText: 2026 The OpenDAP Project
# SPDX-License-Identifier: GPL-3.0-or-later

import routeprofile as prof
from specctra import Quoted, kid, kids


def um(v):
    """mm to the DSN's µm, as a token."""
    s = "%.1f" % (v * 1000.0)
    return s[:-2] if s.endswith(".0") else s


def pt(x, y):
    return [um(x), um(-y)]


def copper_order(pcb):
    return [L[1] for L in kids(kid(pcb, "structure"), "layer")]


def padstack(via, order):
    """A via padstack form: a round shape on every layer of its span."""
    a, b = sorted(order.index(L) for L in via["layers"])
    form = ["padstack", Quoted(via["name"])]
    for L in order[a:b + 1]:
        form.append(["shape", ["circle", L, um(via["pad_mm"])]])
    form.append(["attach", "off"])
    return form


def _rect_poly(r):
    x0, y0, x1, y1 = r
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]


def _poly_form(layer, pts):
    form = ["polygon", layer, "0"]
    for x, y in pts:
        form += pt(x, y)
    return form


def outline_points(structure):
    """The board boundary as KiCad-mm points, from the DSN's boundary path."""
    b = kid(structure, "boundary")
    path = kid(b, "path") or kid(b, "polygon")
    nums = [float(v) for v in path[3:]]
    return [(nums[i] / 1000.0, -nums[i + 1] / 1000.0) for i in range(0, len(nums) - 1, 2)]


def rewrite(pcb, p, stage_name=None, wiring=None):
    """The DSN form `pcb` rewritten in place for profile p and one stage; wiring is route data to protect."""
    prof.check(p)
    st = prof.stage(p, stage_name) if stage_name else None
    structure = kid(pcb, "structure")
    order = copper_order(pcb)
    if order != p["copper_layers"]:
        raise prof.ProfileError("the board's copper layers %s are not the profile's %s" % (order, p["copper_layers"]))
    vias = prof.via_map(p)
    # Layers: route only on the signal layers.
    for L in kids(structure, "layer"):
        t = kid(L, "type")
        t[1] = "signal" if L[1] in p["signal_layers"] else "power"
    # Vias and the default rule; KiCad's keep-outs go (it exports every rule area as one, restrictions or not):
    # the profile's keep-outs and confinement replace them.
    drop = ("via", "rule", "keepout", "wire_keepout", "via_keepout")
    structure[:] = [k for k in structure if not (isinstance(k, list) and k and k[0] in drop)]
    structure.append(["via"] + [Quoted(n) for n in p["default"]["vias"]] +
                     [Quoted(n) for n in vias if n not in p["default"]["vias"]])
    structure.append(["rule", ["width", um(p["default"]["width_mm"])],
                      ["clearance", um(p["default"]["clearance_mm"])]])
    outline = outline_points(structure)
    for pl in p.get("plane", []):
        for L in pl["layers"]:
            pts = pl.get("polygon_mm") or outline
            structure.append(["plane", Quoted(pl["net"]), _poly_form(L, pts)])
    for k in p.get("keepout", []) + (st or {}).get("keepout", []):
        pts = k.get("polygon_mm") or _rect_poly(k["rect_mm"])
        for L in k["layers"]:
            structure.append([k.get("kind", "keepout"), Quoted(""), _poly_form(L, pts)])
    # A power layer with no plane would be routed as a signal layer: no wire may run on it (vias pass).
    planed = {L for pl in p.get("plane", []) for L in pl["layers"]}
    planed |= {pl[2][1] for pl in kids(structure, "plane") if isinstance(pl[2], list)}
    for L in order:
        if L not in p["signal_layers"] and L not in planed:
            structure.append(["wire_keepout", Quoted(""), _poly_form(L, outline)])
    # Library: the profile's padstacks replace KiCad's via padstack.
    library = kid(pcb, "library")
    library[:] = [k for k in library if not (isinstance(k, list) and k[0] == "padstack" and k[1].startswith("Via["))]
    for v in p["via"]:
        library.append(padstack(v, order))
    # Network: classes, and only the stage's nets.
    network = kid(pcb, "network")
    keep = set()
    plane_nets = {pl["net"] for pl in p.get("plane", [])}
    for c in kids(network, "class"):
        kicad_names = c[1].split(",")
        cls = prof.class_for(p, kicad_names)
        cname = cls["name"] if cls else None
        nets = [n for n in c[2:] if not isinstance(n, list)]
        kept = [n for n in nets if prof.in_stage(st, n, cname) or n in plane_nets]
        keep.update(kept)
        layers = (cls or {}).get("layers") or p["signal_layers"]
        use_vias = (cls or {}).get("vias") or p["default"]["vias"]
        clearance = (cls or {}).get("clearance_mm", p["default"]["clearance_mm"])
        c[:] = [c[0], c[1]] + kept + [
            ["circuit", ["use_via"] + [Quoted(v) for v in use_vias], ["use_layer"] + list(layers)],
            ["rule", ["width", um(prof.route_width(p, cls))], ["clearance", um(clearance)]],
        ]
    network[:] = [k for k in network if not (isinstance(k, list) and k[0] == "class" and len(k) == 4)]
    network[:] = [k for k in network if not (isinstance(k, list) and k[0] == "net" and k[1] not in keep)]
    # Wiring: earlier stages' copper, protected.
    w = kid(pcb, "wiring")
    if w is None:
        w = ["wiring"]
        pcb.append(w)
    for t in (wiring or {}).get("tracks", []):
        path = ["path", t["layer"], um(t["width_mm"])]
        for x, y in t["points"]:
            path += pt(x, y)
        w.append(["wire", path, ["net", Quoted(t["net"])], ["type", "protect"]])
    for v in (wiring or {}).get("vias", []):
        w.append(["via", Quoted(v["via"])] + pt(*v["at"]) + [["net", Quoted(v["net"])], ["type", "protect"]])
    # earlier stages' zones: planes of their nets (the router connects the stage's nets to them; a zone of a net
    # outside the stage, like the copper of one, loads as an obstacle without a net)
    for z in (wiring or {}).get("zones", []):
        rings = z["polygon_mm"] if isinstance(z["polygon_mm"][0][0], list) else [z["polygon_mm"]]
        for ring in rings:
            poly = ["polygon", z["layer"], "0"]
            for x, y in ring:
                poly += pt(x, y)
            structure.append(["plane", Quoted(z["net"]), poly])
    return pcb


def net_classes(pcb, p):
    """net -> profile class name (None for the default), from the DSN's classes."""
    out = {}
    for c in kids(kid(pcb, "network"), "class"):
        cls = prof.class_for(p, c[1].split(","))
        for n in c[2:]:
            if not isinstance(n, list):
                out[n] = cls["name"] if cls else None
    return out
