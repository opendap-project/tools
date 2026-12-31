"""The route profile (opendap.route-profile/v1): what the autorouter may use, read from TOML and checked.

A profile names the signal layers, the via padstacks (a blind via may be built as a stack of microvias), the net
classes' layers, widths per layer and clearances, the planes, the keep-outs and the stages. Lengths are mm in the
board's own coordinates (KiCad: x right, y down). Format: docs/specs/route-tool.md.
"""

# SPDX-FileCopyrightText: 2026 The OpenDAP Project
# SPDX-License-Identifier: GPL-3.0-or-later

import fnmatch

SCHEMA = "opendap.route-profile/v1"


class ProfileError(ValueError):
    pass


def _need(d, key, where):
    if key not in d:
        raise ProfileError("%s: '%s' is required" % (where, key))
    return d[key]


def check(p):
    """Raise ProfileError unless p is a usable profile; return p with defaults filled."""
    if p.get("schema") != SCHEMA:
        raise ProfileError("schema must be %s" % SCHEMA)
    layers = _need(p, "copper_layers", "profile")
    signal = _need(p, "signal_layers", "profile")
    for L in signal:
        if L not in layers:
            raise ProfileError("signal layer %s is not a copper layer" % L)
    default = _need(p, "default", "profile")
    for k in ("width_mm", "clearance_mm", "vias"):
        _need(default, k, "[default]")
    vias = {}
    for v in _need(p, "via", "profile"):
        name = _need(v, "name", "[[via]]")
        span = _need(v, "layers", "[[via]] %s" % name)
        if len(span) != 2 or any(L not in layers for L in span):
            raise ProfileError("[[via]] %s: layers must be two copper layers (its span)" % name)
        for k in ("pad_mm", "drill_mm"):
            _need(v, k, "[[via]] %s" % name)
        for s in v.get("stack", []):
            if len(s.get("layers", [])) != 2 or any(L not in layers for L in s["layers"]):
                raise ProfileError("[[via]] %s: each stack entry spans two copper layers" % name)
        vias[name] = v
    for name in default["vias"]:
        if name not in vias:
            raise ProfileError("[default] names an unknown via %s" % name)
    for c in p.get("class", []):
        cname = _need(c, "name", "[[class]]")
        for L in c.get("layers", []):
            if L not in signal:
                raise ProfileError("[[class]] %s: layer %s is not a signal layer" % (cname, L))
        for name in c.get("vias", []):
            if name not in vias:
                raise ProfileError("[[class]] %s names an unknown via %s" % (cname, name))
        w = c.get("width_mm")
        if isinstance(w, dict) and any(L not in layers for L in w):
            raise ProfileError("[[class]] %s: width_mm names a layer that is not copper" % cname)
        cl = c.get("clearance_mm")
        if isinstance(cl, dict) and (not cl or any(L not in layers for L in cl)):
            raise ProfileError("[[class]] %s: clearance_mm names a layer that is not copper" % cname)
        n = c.get("neck_mm")
        if n is not None:
            widths = list(w.values()) if isinstance(w, dict) else [w if w is not None else default["width_mm"]]
            if not isinstance(n, (int, float)) or n <= 0 or n >= min(widths):
                raise ProfileError("[[class]] %s: neck_mm must be a width under the class's narrowest (%g mm)"
                                   % (cname, min(widths)))
    for pl in p.get("plane", []):
        _need(pl, "net", "[[plane]]")
        if any(L not in layers for L in _need(pl, "layers", "[[plane]]")):
            raise ProfileError("[[plane]] %s: unknown layer" % pl["net"])
    for k in p.get("keepout", []):
        if any(L not in layers for L in _need(k, "layers", "[[keepout]]")):
            raise ProfileError("[[keepout]]: unknown layer")
        if "rect_mm" not in k and "polygon_mm" not in k:
            raise ProfileError("[[keepout]]: rect_mm or polygon_mm is required")
    for r in p.get("area_rule", []):
        _need(r, "area", "[[area_rule]]")
        if r.get("kind", "keepout") not in ("keepout", "wire_keepout", "via_keepout"):
            raise ProfileError("[[area_rule]] %s: kind is keepout, wire_keepout or via_keepout" % r["area"])
    for u in p.get("unread_rule", []):
        if not str(u.get("rule", "")).strip() or not str(u.get("reason", "")).strip():
            raise ProfileError("[[unread_rule]] needs `rule` (the .kicad_dru rule's name) and `reason`")
    for c in p.get("cut", []):
        cname = _need(c, "name", "[[cut]]")
        if not str(c.get("reason", "")).strip():
            raise ProfileError("[[cut]] %s needs a `reason` (what the cut is and where its capacity comes from)" % cname)
        if any(len(c.get(k, [])) != 2 for k in ("from", "to")):
            raise ProfileError("[[cut]] %s: from and to are points [x, y] (KiCad mm)" % cname)
        cap = _need(c, "capacity", "[[cut]] %s" % cname)
        for L in list(cap) + list(c.get("nets", {})):
            if L not in layers:
                raise ProfileError("[[cut]] %s: %s is not a copper layer" % (cname, L))
    for s in p.get("stage", []):
        _need(s, "name", "[[stage]]")
        if "nets" not in s and "names" not in s:
            raise ProfileError("[[stage]] %s: 'nets' or 'names' is required" % s["name"])
    return p


def via_map(p):
    return {v["name"]: v for v in p["via"]}


def class_map(p):
    return {c["name"]: c for c in p.get("class", [])}


def class_for(p, kicad_classes):
    """The profile class of a net from its KiCad class names (first match), or None for the default."""
    cm = class_map(p)
    for name in kicad_classes:
        if name in cm:
            return cm[name]
    return None


def width_on(p, cls, layer):
    """Drawn width (mm) of a class on a layer."""
    w = (cls or {}).get("width_mm", p["default"]["width_mm"])
    if isinstance(w, dict):
        return w.get(layer, max(w.values()))
    return w


def clearance_on(p, cls, layer):
    """Clearance (mm) of a class on a layer: one value, or a table per layer (a layer it leaves out takes the
    table's largest)."""
    c = (cls or {}).get("clearance_mm", p["default"]["clearance_mm"])
    if isinstance(c, dict):
        return c.get(layer, max(c.values()))
    return c


def pour_width_on(cls, layer):
    """The width a pour class's route becomes on a layer (a zone along the route), or None."""
    w = (cls or {}).get("pour_width_mm")
    if isinstance(w, dict):
        return w.get(layer, max(w.values()))
    return w


def route_width(p, cls):
    """The width the autorouter routes a class at: its widest, so narrowing on a layer only adds clearance."""
    w = (cls or {}).get("width_mm", p["default"]["width_mm"])
    return max(w.values()) if isinstance(w, dict) else w


def stage(p, name):
    for r in p.get("area_rule", []):
        _need(r, "area", "[[area_rule]]")
        if r.get("kind", "keepout") not in ("keepout", "wire_keepout", "via_keepout"):
            raise ProfileError("[[area_rule]] %s: kind is keepout, wire_keepout or via_keepout" % r["area"])
    for s in p.get("stage", []):
        if s["name"] == name:
            return s
    raise ProfileError("no stage named %s" % name)


def in_stage(st, net, cls_name):
    """True when a net belongs to a stage: a pattern matches its name, or `class:<name>` its profile class."""
    def match(pats):
        for pat in pats:
            if pat.startswith("class:"):
                if cls_name == pat[6:]:
                    return True
            elif fnmatch.fnmatchcase(net, pat):
                return True
        return False
    if st is None:
        return True
    if "names" in st:
        return net in st["names"]
    return match(st["nets"]) and not match(st.get("exclude", []))
