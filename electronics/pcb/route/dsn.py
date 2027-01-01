"""Rewrite a KiCad-exported Specctra DSN for one routing stage of a route profile (Python 3.9, standard library).

KiCad's export carries one through via, its net classes' single width and no planes. The rewrite gives the
autorouter what the profile says: only the signal layers route (the others become power layers), the profile's
via padstacks (blind spans included), each class's layers, widest width, clearance and vias, the planes over the
board outline, the keep-outs, only the stage's nets, and the copper of earlier stages as protected wiring.
DSN coordinates are µm with y up (KiCad's y negated); the profile and route data use KiCad mm.
"""

# SPDX-FileCopyrightText: 2026 The OpenDAP Project
# SPDX-License-Identifier: GPL-3.0-or-later

import math

import boardrules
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


def _segment_poly(a, b, r):
    """A closed polygon that covers a track segment of half-width r: its sides and two half-octagon caps,
    circumscribed so the round ends stay inside."""
    (x0, y0), (x1, y1) = a, b
    ang = math.atan2(y1 - y0, x1 - x0) if (x1, y1) != (x0, y0) else 0.0
    R = r / math.cos(math.pi / 8)
    pts = []
    for cx, cy, base in ((x1, y1, ang), (x0, y0, ang + math.pi)):
        for k in range(5):
            t = base - math.pi / 2 + k * math.pi / 4
            pts.append((cx + R * math.cos(t), cy + R * math.sin(t)))
    return pts + [pts[0]]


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


def _kicad_names(dsn_class):
    names = dsn_class.split(",")
    return ["Default" if n == "kicad_default" else n for n in names]


def _floors(rules, names, layers):
    """{layer: (width, clearance)} the board's rules hold a track of these classes to."""
    return {L: boardrules.floor(rules, names, L) for L in layers}


def edge_band(outline, layers, edge):
    """Keep-outs along every outline edge, `edge` mm to each side and past each end, on each layer."""
    out = []
    for (x0, y0), (x1, y1) in zip(outline, outline[1:]):
        d = math.hypot(x1 - x0, y1 - y0)
        if d < 1e-9:
            continue
        ux, uy = (x1 - x0) / d * edge, (y1 - y0) / d * edge
        nx, ny = -uy, ux
        a, b = (x0 - ux, y0 - uy), (x1 + ux, y1 + uy)
        quad = [(a[0] - nx, a[1] - ny), (b[0] - nx, b[1] - ny), (b[0] + nx, b[1] + ny), (a[0] + nx, a[1] + ny),
                (a[0] - nx, a[1] - ny)]
        for L in layers:
            out.append(["keepout", Quoted("edge"), _poly_form(L, quad)])
    return out


def _check_classes(pcb, p, rules):
    missing = [c["name"] for c in p.get("class", []) if c["name"] not in rules["class_names"]]
    if missing:
        raise prof.ProfileError("[[class]] %s matches no net class of the board's .kicad_pro: is the board's "
                                ".kicad_pro beside it, and is the class named as there?" % ", ".join(missing))
    named = [n for n in rules["class_names"] if n != "Default"]
    dsn_names = {n for c in kids(kid(pcb, "network"), "class") for n in c[1].split(",")}
    if named and p.get("class") and not dsn_names - {"kicad_default", "Default"}:
        raise prof.ProfileError("the board's net classes did not reach the DSN (every net in kicad_default, the "
                                "project names %s): export the board with its .kicad_pro beside it"
                                % ", ".join(named[:5]))


def rewrite(pcb, p, stage_name=None, wiring=None, rules=None):
    """The DSN form `pcb` rewritten in place for profile p and one stage; wiring is route data to protect; rules
    (boardrules.load) are the board's own: their widths and clearances are floors, their edge clearance a band."""
    prof.check(p)
    if rules is not None:
        _check_classes(pcb, p, rules)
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
    dw, dc = p["default"]["width_mm"], p["default"]["clearance_mm"]
    if rules is not None:
        fl = _floors(rules, ["Default"], p["signal_layers"]).values()
        dw, dc = max([dw] + [f[0] for f in fl]), max([dc] + [f[1] for f in fl])
    structure.append(["rule", ["width", um(dw)], ["clearance", um(dc)]])
    outline = outline_points(structure)
    if rules is not None and rules["edge_clearance_mm"] > 0:
        structure.extend(edge_band(outline, p["signal_layers"], rules["edge_clearance_mm"]))
    # KiCad exports a zone as a plane over the zone's outline; a profile plane of the same net and layer replaces
    # it (run passes the zone's filled islands, which the outline would join into one)
    mine = {(pl["net"], L) for pl in p.get("plane", []) for L in pl["layers"]}
    structure[:] = [k for k in structure if not (isinstance(k, list) and k[0] == "plane" and isinstance(k[2], list)
                                                 and (str(k[1]), k[2][1]) in mine)]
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
    plane_nets = {pl["net"] for pl in p.get("plane", [])} if (st or {}).get("planes", True) else set()
    for c in kids(network, "class"):
        kicad_names = c[1].split(",")
        cls = prof.class_for(p, kicad_names)
        cname = cls["name"] if cls else None
        nets = [n for n in c[2:] if not isinstance(n, list)]
        kept = [n for n in nets if prof.in_stage(st, n, cname) or n in plane_nets]
        keep.update(kept)
        layers = (cls or {}).get("layers") or p["signal_layers"]
        use_vias = (cls or {}).get("vias") or p["default"]["vias"]
        clr = {L: prof.clearance_on(p, cls, L) for L in layers}
        width = prof.route_width(p, cls)
        if rules is not None:
            fl = _floors(rules, _kicad_names(c[1]), layers)
            # a class's width is designed (impedance, current): under the board's floor it is the profile's
            # error; a pour class is held to its pour width. Clearance only rises to the floor.
            if cls:
                drawn = {L: prof.pour_width_on(cls, L) or prof.width_on(p, cls, L) for L in fl}
                bad = ["%s on %s: width %g mm under the board's %g mm" % (cname, L, drawn[L], f[0])
                       for L, f in fl.items() if drawn[L] < f[0] - 1e-9]
                if bad:
                    raise prof.ProfileError("[[class]] " + "; ".join(bad))
            else:
                width = max([width] + [f[0] for f in fl.values()])
            clr = {L: max(v, fl[L][1]) for L, v in clr.items()}
        # one clearance for the class, the least of its layers; a layer that keeps more gets a layer_rule
        clearance = min(clr.values())
        c[:] = [c[0], c[1]] + kept + [
            ["circuit", ["use_via"] + [Quoted(v) for v in use_vias], ["use_layer"] + list(layers)],
            ["rule", ["width", um(width)], ["clearance", um(clearance)]],
        ] + [["layer_rule", L, ["rule", ["clearance", um(v)]]] for L, v in clr.items() if v > clearance + 1e-9]
    network[:] = [k for k in network if not (isinstance(k, list) and k[0] == "class"
                                             and not any(not isinstance(n, list) for n in k[2:]))]   # no nets left
    network[:] = [k for k in network if not (isinstance(k, list) and k[0] == "net" and k[1] not in keep)]
    # Wiring: earlier stages' copper of the stage's nets, protected. Copper of a net the stage leaves out is
    # keep-outs on its layers: Freerouting drops a wire or via whose net is not in the network, and files net-less
    # wiring under the plane net, which would let the plane's fanout join it.
    w = kid(pcb, "wiring")
    if w is None:
        w = ["wiring"]
        pcb.append(w)
    vias = {v["name"]: v for v in p["via"]}
    for t in (wiring or {}).get("tracks", []):
        if t["net"] not in keep:
            for a, b in zip(t["points"], t["points"][1:]):
                structure.append(["keepout", Quoted(""), _poly_form(t["layer"], _segment_poly(a, b, t["width_mm"] / 2))])
            continue
        path = ["path", t["layer"], um(t["width_mm"])]
        for x, y in t["points"]:
            path += pt(x, y)
        w.append(["wire", path, ["net", Quoted(t["net"])], ["type", "protect"]])
    for v in (wiring or {}).get("vias", []):
        if v["net"] not in keep:
            via = vias.get(v["via"])
            span = order
            if via:
                i0, i1 = sorted(order.index(L) for L in via["layers"])
                span = order[i0:i1 + 1]
            pad = via["pad_mm"] if via else max(x["pad_mm"] for x in p["via"])
            for L in span:
                structure.append(["keepout", Quoted(""), ["circle", L, um(pad)] + pt(*v["at"])])
            continue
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


def class_counts(pcb, p):
    """{profile class (or '[default]'): net count} of the exported DSN."""
    out = {c["name"]: 0 for c in p.get("class", [])}
    for cname in net_classes(pcb, p).values():
        k = cname or "[default]"
        out[k] = out.get(k, 0) + 1
    return out
