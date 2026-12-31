"""Length, delay and via count per net from route data, and the profile's matching groups checked (Python 3.9).

A net's length is the sum of its track segments (for a two-pin net, its route). Delay uses the profile's
`delay_ps_per_mm` per layer, so a group that changes layers is matched in delay (PCB practice: match delay, not
length); a skew limit given in mm is converted with the fastest layer's delay, the conservative way.
"""

# SPDX-FileCopyrightText: 2026 The OpenDAP Project
# SPDX-License-Identifier: GPL-3.0-or-later

import fnmatch
import math


def per_net(route, delays):
    nets = {}
    for t in route.get("tracks", []):
        n = nets.setdefault(t["net"], {"length_mm": 0.0, "delay_ps": 0.0, "vias": 0, "layers": {}})
        pts = t["points"]
        L = sum(math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))
        n["length_mm"] += L
        n["delay_ps"] += L * delays.get(t["layer"], 0.0)
        n["layers"][t["layer"]] = n["layers"].get(t["layer"], 0.0) + L
    for v in route.get("vias", []):
        n = nets.setdefault(v["net"], {"length_mm": 0.0, "delay_ps": 0.0, "vias": 0, "layers": {}})
        n["vias"] += 1
    for n in nets.values():
        n["length_mm"] = round(n["length_mm"], 4)
        n["delay_ps"] = round(n["delay_ps"], 3)
        n["layers"] = {k: round(v, 4) for k, v in sorted(n["layers"].items())}
    return nets


def _members(nets, patterns):
    return sorted(n for n in nets if any(fnmatch.fnmatchcase(n, p) for p in patterns))


def check_groups(route, p):
    """[{group, verdict, ...}] for every [[match]] group of the profile."""
    delays = p.get("delay_ps_per_mm", {})
    fastest = min(delays.values()) if delays else None
    nets = per_net(route, delays)
    results = []
    for g in p.get("match", []):
        members = _members(nets, g["nets"])
        row = {"group": g["name"], "members": len(members), "verdict": "pass", "why": []}
        if g.get("min_members") and len(members) < g["min_members"]:
            row["verdict"] = "fail"
            row["why"].append("%d routed members, %d expected" % (len(members), g["min_members"]))
        for m in members:
            n = nets[m]
            if "max_length_mm" in g and n["length_mm"] > g["max_length_mm"]:
                row["verdict"] = "fail"
                row["why"].append("%s %.2f mm > %.2f mm" % (m, n["length_mm"], g["max_length_mm"]))
            if "max_vias" in g and n["vias"] > g["max_vias"]:
                row["verdict"] = "fail"
                row["why"].append("%s %d vias > %d" % (m, n["vias"], g["max_vias"]))
        if "max_skew_mm" in g and members:
            ref = _members(nets, g["reference"]) if g.get("reference") else members
            if ref:
                use_delay = bool(delays)
                key = "delay_ps" if use_delay else "length_mm"
                lo = min(nets[m][key] for m in members + ref)
                hi = max(nets[m][key] for m in members + ref)
                # Against a reference: each member to the reference's delay; otherwise the group's spread.
                if g.get("reference"):
                    r = sum(nets[m][key] for m in ref) / len(ref)
                    spread = max(abs(nets[m][key] - r) for m in members)
                else:
                    spread = hi - lo
                skew_mm = spread / fastest if use_delay else spread
                row["skew_mm"] = round(skew_mm, 4)
                if skew_mm > g["max_skew_mm"]:
                    row["verdict"] = "fail"
                    row["why"].append("skew %.3f mm > %.3f mm" % (skew_mm, g["max_skew_mm"]))
        results.append(row)
    return {"nets": nets, "groups": results}
