"""Steady-state thermal networks: nodes, links and heat sources, solved for the node temperatures (standard library
only). The generic engine of a device's thermal model; the device's own data (geometry, materials, sources) lives in
the device's repository, which builds the network and reads the result.

A network is a dict (or the same as TOML or JSON):

    nodes   = [{id, fixed_c?}]                   a node with fixed_c is a boundary (the ambient)
    links   = [{id?, a, b, kind, ...}]           kinds below; id defaults to "link-<n>"
    sources = [{node, w}]                        heat into a node, W

Link kinds (SI units):

    conductance  g_w_k                           a given conductance
    slab         k_w_mk, area_m2, thickness_m    conduction through a slab (or a bundle: area the total section)
    gap          area_m2, thickness_m, emissivity [e1, e2]
                 a thin enclosed air layer: conduction through still air (no convection: the layers here are a few
                 millimetres) and radiation between two parallel faces
    surface      area_m2, orientation (vertical | up | down), length_m, emissivity, contact_g_w_k?
                 an outer face to the ambient node b: natural convection and radiation to surroundings at b's
                 temperature; orientation "none" leaves convection out (a face lying on something)

Natural convection: vertical plates by Churchill and Chu (laminar form, Ra < 1e9); horizontal plates, hot face up
0.54 Ra^1/4 (Ra 1e4 to 1e7) and hot face down 0.27 Ra^1/4 (Ra 1e5 to 1e10), the characteristic length area over
perimeter for horizontal plates (Incropera et al., Fundamentals of Heat and Mass Transfer, §9.6). Air properties at
the film temperature, interpolated linearly between 300 K and 350 K (Incropera Table A.4). The non-linear links are
solved by fixed-point iteration on linearised conductances.
"""
import math

SIGMA = 5.670374419e-8          # W/(m2 K4), CODATA 2018
G = 9.81
AIR_300 = {"k": 26.3e-3, "nu": 15.89e-6, "alpha": 22.5e-6, "pr": 0.707}
AIR_350 = {"k": 30.0e-3, "nu": 20.92e-6, "alpha": 29.9e-6, "pr": 0.700}


def kelvin(c):
    return c + 273.15


def air(t_c):
    """Dry air at 1 atm, linear between 300 K and 350 K (extrapolated outside)."""
    f = (kelvin(t_c) - 300.0) / 50.0
    return {key: AIR_300[key] + f * (AIR_350[key] - AIR_300[key]) for key in AIR_300}


def h_radiation(t1_c, t2_c, emissivity):
    """Linearised radiation coefficient between a face at t1 and surroundings at t2, W/(m2 K)."""
    a, b = kelvin(t1_c), kelvin(t2_c)
    return emissivity * SIGMA * (a * a + b * b) * (a + b)


def h_natural(t_s, t_inf, orientation, length_m):
    """Natural convection coefficient of a face at t_s in air at t_inf, W/(m2 K)."""
    dt = t_s - t_inf
    if dt == 0 or orientation == "none":
        return 0.0
    film = (t_s + t_inf) / 2.0
    p = air(film)
    ra = G * (1.0 / kelvin(film)) * abs(dt) * length_m ** 3 / (p["nu"] * p["alpha"])
    if orientation == "vertical":
        nu = 0.68 + 0.670 * ra ** 0.25 / (1 + (0.492 / p["pr"]) ** (9.0 / 16.0)) ** (4.0 / 9.0)
    elif orientation in ("up", "down"):
        hot_up = (orientation == "up") == (dt > 0)        # a cold face down behaves as a hot face up
        nu = (0.54 if hot_up else 0.27) * ra ** 0.25
    else:
        raise ValueError("unknown orientation %r" % orientation)
    return nu * p["k"] / length_m


def link_g(link, ta, tb):
    """The link's conductance at the temperatures of its ends, W/K."""
    kind = link["kind"]
    if kind == "conductance":
        return float(link["g_w_k"])
    if kind == "slab":
        return link["k_w_mk"] * link["area_m2"] / link["thickness_m"]
    if kind == "gap":
        e1, e2 = link.get("emissivity", [0.9, 0.9])
        eff = 1.0 / (1.0 / e1 + 1.0 / e2 - 1.0)
        k = air((ta + tb) / 2.0)["k"]
        return k * link["area_m2"] / link["thickness_m"] + h_radiation(ta, tb, eff) * link["area_m2"]
    if kind == "surface":
        h = h_natural(ta, tb, link.get("orientation", "vertical"), link.get("length_m", 0.05))
        h += h_radiation(ta, tb, link.get("emissivity", 0.9))
        return h * link["area_m2"] + float(link.get("contact_g_w_k", 0.0))
    raise ValueError("unknown link kind %r" % kind)


def _gauss(a, b):
    n = len(b)
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(a[r][c]))
        if abs(a[p][c]) < 1e-15:
            raise ValueError("the network is singular: a node has no path to a fixed-temperature node")
        a[c], a[p] = a[p], a[c]
        b[c], b[p] = b[p], b[c]
        for r in range(c + 1, n):
            f = a[r][c] / a[c][c]
            if f:
                for k in range(c, n):
                    a[r][k] -= f * a[c][k]
                b[r] -= f * b[c]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        x[r] = (b[r] - sum(a[r][k] * x[k] for k in range(r + 1, n))) / a[r][r]
    return x


def solve(net, tol=1e-6, max_iter=200):
    """Node temperatures (t_c), each link's heat flow from a to b (q_w) and conductance (g_w_k), and iterations."""
    nodes = net["nodes"]
    ids = [n["id"] for n in nodes]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate node ids")
    fixed = {n["id"]: float(n["fixed_c"]) for n in nodes if "fixed_c" in n}
    if not fixed:
        raise ValueError("the network has no fixed-temperature node")
    free = [i for i in ids if i not in fixed]
    index = {i: k for k, i in enumerate(free)}
    links = []
    for k, l in enumerate(net.get("links", []), 1):
        for end in (l["a"], l["b"]):
            if end not in ids:
                raise ValueError("link %s names an unknown node %r" % (l.get("id", k), end))
        links.append(dict(l, id=l.get("id", "link-%d" % k)))
    q_in = {i: 0.0 for i in ids}
    for s in net.get("sources", []):
        if s["node"] not in ids:
            raise ValueError("source names an unknown node %r" % s["node"])
        q_in[s["node"]] += float(s["w"])
    t = dict(fixed)
    start = min(fixed.values()) + 10.0
    for i in free:
        t[i] = start
    it = 0
    for it in range(1, max_iter + 1):
        g = {l["id"]: link_g(l, t[l["a"]], t[l["b"]]) for l in links}
        n = len(free)
        a = [[0.0] * n for _ in range(n)]
        b = [q_in[i] for i in free]
        for l in links:
            gv, x, y = g[l["id"]], l["a"], l["b"]
            for p, o in ((x, y), (y, x)):
                if p in index:
                    a[index[p]][index[p]] += gv
                    if o in index:
                        a[index[p]][index[o]] -= gv
                    else:
                        b[index[p]] += gv * t[o]
        x = _gauss(a, b) if n else []
        new = dict(fixed)
        new.update({i: x[index[i]] for i in free})
        delta = max([abs(new[i] - t[i]) for i in free] or [0.0])
        t = {i: (new[i] + t[i]) / 2.0 if it > 50 else new[i] for i in ids}    # damp late iterations
        if delta < tol:
            break
    g = {l["id"]: link_g(l, t[l["a"]], t[l["b"]]) for l in links}
    q = {l["id"]: g[l["id"]] * (t[l["a"]] - t[l["b"]]) for l in links}
    return {"t_c": t, "q_w": q, "g_w_k": g, "iterations": it}


def power_for(net, node, limit_c, scale_ids=None, lo=0.0, hi=2.0, tol=1e-4):
    """The factor on the sources (all, or those whose node is in scale_ids) that brings `node` to limit_c: the
    largest load the network holds within a temperature limit. Bisection; returns (factor, result)."""
    def run(f):
        srcs = [dict(s, w=s["w"] * f) if (scale_ids is None or s["node"] in scale_ids) else s for s in net["sources"]]
        return solve(dict(net, sources=srcs))
    if run(lo)["t_c"][node] > limit_c:
        return 0.0, run(lo)
    while run(hi)["t_c"][node] < limit_c:
        hi *= 2.0
        if hi > 1e6:
            raise ValueError("the limit is never reached")
    while hi - lo > tol:
        mid = (lo + hi) / 2.0
        if run(mid)["t_c"][node] > limit_c:
            hi = mid
        else:
            lo = mid
    return lo, run(lo)
