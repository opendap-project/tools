"""Cut budgets ([[cut]]): the tracks of the route data that cross a cut, per layer, against its capacity, and the
nets a layer lets across it (Python 3.9).

A cut is a segment (KiCad mm) that later stages share with earlier ones: a shield frame's land, a corridor
between two packages. Its capacity per layer is the number of tracks it takes there, as the board's own study
counts it; every crossing takes a place, so a net that goes over a cut and back takes two. `nets` limits a
layer to the nets its patterns match (for example impedance classes on the inner layer, the rest on L1).
"""

# SPDX-FileCopyrightText: 2026 The OpenDAP Project
# SPDX-License-Identifier: GPL-3.0-or-later

import fnmatch


def _orient(p, q, r):
    return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])


def _crosses(a, b, c, d):
    """The segments ab and cd cross at one point inside both (touching does not count)."""
    return _orient(a, b, c) * _orient(a, b, d) < 0 and _orient(c, d, a) * _orient(c, d, b) < 0


def crossings(data, cut, layer):
    """[net] once per track segment on the layer that crosses the cut."""
    a, b = tuple(cut["from"]), tuple(cut["to"])
    out = []
    for t in data.get("tracks", []):
        if t["layer"] != layer:
            continue
        pts = t["points"]
        out += [t["net"] for i in range(len(pts) - 1) if _crosses(tuple(pts[i]), tuple(pts[i + 1]), a, b)]
    return out


def check(data, p):
    """One result per cut and layer: crossings, capacity, verdict and why."""
    results = []
    for cut in p.get("cut", []):
        for layer in sorted(cut["capacity"]):
            nets = crossings(data, cut, layer)
            cap = cut["capacity"][layer]
            why = []
            if len(nets) > cap:
                why.append("%d crossings over a capacity of %d" % (len(nets), cap))
            allowed = cut.get("nets", {}).get(layer)
            if allowed is not None:
                foreign = sorted({n for n in nets if not any(fnmatch.fnmatchcase(n, pat) for pat in allowed)})
                if foreign:
                    why.append("nets this layer does not allow across the cut: %s" % ", ".join(foreign[:8]))
            results.append({"cut": cut["name"], "layer": layer, "crossings": len(nets), "capacity": cap,
                            "verdict": "FAIL" if why else "PASS", "why": why})
    return results
