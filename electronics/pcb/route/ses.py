"""Read a Specctra session (SES) into route data (opendap.route/v1), in KiCad mm (Python 3.9, standard library).

Route data is what a routing run produced, as plain JSON: tracks (net, layer, width, points) and vias (net, the
profile's via name, position). An SES gives coordinates in its `(resolution <unit> <n>)` units with y up; route
data keeps KiCad's mm with y down. A track's width is the class's width on its layer from the profile (the
autorouter routed at the class's widest).
"""

# SPDX-FileCopyrightText: 2026 The OpenDAP Project
# SPDX-License-Identifier: GPL-3.0-or-later

import routeprofile as prof
from specctra import kid, kids

UNIT_MM = {"um": 0.001, "mil": 0.0254, "mm": 1.0, "inch": 25.4, "cm": 10.0}
SCHEMA = "opendap.route/v1"


def scale_of(routes):
    r = kid(routes, "resolution")
    if r is None:
        return UNIT_MM["um"]
    return UNIT_MM[r[1]] / float(r[2])


def fixed(form):
    """True for a wire or via the router was told to keep (type protect or fix)."""
    t = kid(form, "type")
    return t is not None and len(t) > 1 and t[1] in ("protect", "fix")


def read(session, p=None, net_classes=None):
    """Route data from a parsed SES. net_classes maps a net to its profile class name (for widths per layer)."""
    routes = kid(session, "routes")
    if routes is None:
        raise ValueError("the session has no routes")
    k = scale_of(routes)
    cm = prof.class_map(p) if p else {}
    tracks, vias = [], []
    out = kid(routes, "network_out")
    for net in kids(out, "net") if out else []:
        name = net[1]
        cls = cm.get((net_classes or {}).get(name))
        for w in kids(net, "wire"):
            path = kid(w, "path")
            if path is None or fixed(w):
                continue   # an earlier stage's protected copper comes back unchanged: not this stage's
            layer = path[1]
            nums = [float(v) for v in path[3:]]
            pts = [[round(nums[i] * k, 6), round(-nums[i + 1] * k, 6)] for i in range(0, len(nums) - 1, 2)]
            width = prof.width_on(p, cls, layer) if p else round(float(path[2]) * k, 6)
            t = {"net": name, "layer": layer, "width_mm": width, "points": pts}
            if cls and cls.get("pour_width_mm"):
                t["pour_width_mm"] = prof.pour_width_on(cls, layer)
            tracks.append(t)
        for v in kids(net, "via"):
            if fixed(v):
                continue
            vias.append({"net": name, "via": v[1], "at": [round(float(v[2]) * k, 6), round(-float(v[3]) * k, 6)]})
    return {"schema": SCHEMA, "tracks": tracks, "vias": vias}


def merge(*datas):
    """Route data of several stages, in order."""
    out = {"schema": SCHEMA, "tracks": [], "vias": []}
    for d in datas:
        out["tracks"] += d.get("tracks", [])
        out["vias"] += d.get("vias", [])
        if d.get("zones"):
            out.setdefault("zones", []).extend(d["zones"])
    return out
