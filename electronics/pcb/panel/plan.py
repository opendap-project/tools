"""odw pcb panel, the plan: where a board can carry break tabs, which tabs it gets, and the panel round it (boards
and rails), with the plan's checks. Python 3.9, no KiCad: build.py draws the plan with KiKit.

Frame: the board export's (mm, +y up, the board's centre at the origin); the panel's origin is its centre. An edge
coordinate runs along the edge: y on the left and right edges, x on the top and bottom ones.
"""
import math

EDGES = ("left", "right", "top", "bottom")


def _r(v):
    return round(v + 0.0, 2)


def _perp(box, edge, outline):
    """A part box's distance from an edge line (negative past it)."""
    x0, y0, x1, y1 = outline
    return {"left": box[0] - x0, "right": x1 - box[2], "bottom": box[1] - y0, "top": y1 - box[3]}[edge]


def _along(box, edge):
    return (box[1], box[3]) if edge in ("left", "right") else (box[0], box[2])


def _blocks(facts, rules, edge):
    """What keeps tabs off an edge, as (from, to, why) along it: no MLCC within rules' mlcc_mm of the tab (PCB-B-03:
    a circle round the part's box), no other part within part_mm of the edge."""
    b = facts["board"]
    out = []
    for p in facts["parts"]:
        if p.get("box") is None or p["ref"].startswith(tuple(rules.get("skip_prefixes", []))):
            continue
        d = max(_perp(p["box"], edge, b["outline"]), 0.0)
        a0, a1 = _along(p["box"], edge)
        if p["ref"].startswith(tuple(rules["mlcc_prefixes"])) and d < rules["mlcc_mm"]:
            h = math.sqrt(rules["mlcc_mm"] ** 2 - d ** 2)
            out.append((a0 - h, a1 + h, "%s within %g mm of a tab (MLCC)" % (p["ref"], rules["mlcc_mm"])))
        elif d < rules["part_mm"]:
            out.append((a0, a1, "%s within %g mm of the edge" % (p["ref"], rules["part_mm"])))
    return out


def _edge_pieces(facts, rules, edge):
    """The edge cut in order into ("free", from, to) and ("blocked", from, to, [why]) pieces, off the corners."""
    x0, y0, x1, y1 = facts["board"]["outline"]
    rad = facts["board"].get("corner_radius_mm", 0.0)
    lo, hi = (y0, y1) if edge in ("left", "right") else (x0, x1)
    pieces, at = [], lo + rad
    cur = None
    for s, e, why in sorted(_blocks(facts, rules, edge)):
        s, e = max(s, lo + rad), min(e, hi - rad)
        if e <= s:
            continue
        if cur and s <= cur[2] + 1e-9:
            cur[2] = max(cur[2], e)
            cur[3].append(why)
            continue
        if cur:
            pieces.append(tuple(cur))
            at = cur[2]
        if s > at:
            pieces.append(("free", at, s))
        cur = ["blocked", s, e, [why]]
    if cur:
        pieces.append(tuple(cur))
        at = cur[2]
    if at < hi - rad:
        pieces.append(("free", at, hi - rad))
    return lo, hi, rad, pieces


def tab_spans(facts, rules):
    """The spans of each edge where a tab may sit: off the corners' radius, clear of what _blocks names; spans under
    min_span_mm go."""
    out = {}
    for edge in EDGES:
        _, _, _, pieces = _edge_pieces(facts, rules, edge)
        out[edge] = [[_r(p[1]), _r(p[2])] for p in pieces
                     if p[0] == "free" and p[2] - p[1] >= rules["min_span_mm"] - 1e-9]
    return out


def rejected(facts, rules):
    """Every stretch of each edge that carries no tab span, with the reason: the corner radius, the parts that block
    it, or a free stretch shorter than min_span_mm."""
    out = {}
    for edge in EDGES:
        lo, hi, rad, pieces = _edge_pieces(facts, rules, edge)
        rows = [{"from": _r(lo), "to": _r(lo + rad), "why": "corner radius"}] if rad else []
        for p in pieces:
            if p[0] == "blocked":
                rows.append({"from": _r(p[1]), "to": _r(p[2]), "why": "; ".join(dict.fromkeys(p[3]))})
            elif p[2] - p[1] < rules["min_span_mm"] - 1e-9:
                rows.append({"from": _r(p[1]), "to": _r(p[2]),
                             "why": "free, %.2f mm < %g mm" % (p[2] - p[1], rules["min_span_mm"])})
        if rad:
            rows.append({"from": _r(hi - rad), "to": _r(hi), "why": "corner radius"})
        out[edge] = rows
    return out


def support(facts, tabs):
    """The longest stretch of outline between two neighbouring tabs (centre to centre, walking the outline's
    rectangle anticlockwise from the bottom-left corner; the corners' rounding is not taken off)."""
    x0, y0, x1, y1 = facts["board"]["outline"]
    w, h = x1 - x0, y1 - y0
    per = 2 * (w + h)
    walk = {"bottom": lambda a: a - x0, "right": lambda a: w + a - y0, "top": lambda a: w + h + x1 - a,
            "left": lambda a: 2 * w + h + y1 - a}
    s = sorted(walk[t["edge"]](t["at"]) for t in tabs)
    if not s:
        return {"max_gap_mm": _r(per)}
    gaps = [b - a for a, b in zip(s, s[1:])] + [per - s[-1] + s[0]]
    return {"max_gap_mm": _r(max(gaps))}


def choose_tabs(spans, counts, width):
    """counts[edge] tabs per edge, each given to the span with the most length per tab; within a span the tabs
    divide it evenly. Raises ValueError when an edge has no span or a tab does not fit."""
    tabs = []
    for edge, n in counts.items():
        sp = spans.get(edge, [])
        if n and not sp:
            raise ValueError("edge %s: no free span for a tab" % edge)
        k = [0] * len(sp)
        for _ in range(n):
            i = max(range(len(sp)), key=lambda j: (sp[j][1] - sp[j][0]) / (k[j] + 1))
            k[i] += 1
        ats = []
        for (s, e), m in zip(sp, k):
            step = (e - s) / (m + 1) if m else 0
            if m and (step < width / 2 - 1e-9 or (m > 1 and step < width - 1e-9)):
                raise ValueError("edge %s: %d tab(s) of %.2f mm do not fit the span %.2f to %.2f" % (edge, m, width, s, e))
            ats += [_r(s + step * (i + 1)) for i in range(m)]
        tabs += [{"edge": edge, "at": a, "width": width} for a in sorted(ats)]
    return tabs


def layout(facts, cfg):
    """The panel: a grid of boards and rails on two opposite sides ("lr" or "tb"), the
    boards' spacing from the grid. Returns the boards' centres, the
    rails' boxes and the size. The rails' fiducials and tooling holes are KiKit's (build.py)."""
    x0, y0, x1, y1 = facts["board"]["outline"]
    w, h = x1 - x0, y1 - y0
    g, r = cfg["boards"], cfg["rails"]
    gw = g["cols"] * w + (g["cols"] - 1) * g["space_mm"]
    gh = g["rows"] * h + (g["rows"] - 1) * g["space_mm"]
    boards = [[_r(-gw / 2 + w / 2 + c * (w + g["space_mm"])), _r(-gh / 2 + h / 2 + k * (h + g["space_mm"]))]
              for k in range(g["rows"]) for c in range(g["cols"])]
    rw, s = r["width_mm"], g["space_mm"]  # KiKit keeps the boards' spacing between the grid and each rail
    if r["sides"] == "lr":
        W, H = gw + 2 * (s + rw), gh
        rails = [[-W / 2, -H / 2, -gw / 2 - s, H / 2], [gw / 2 + s, -H / 2, W / 2, H / 2]]
    else:
        W, H = gw, gh + 2 * (s + rw)
        rails = [[-W / 2, -H / 2, W / 2, -gh / 2 - s], [-W / 2, gh / 2 + s, W / 2, H / 2]]
    return {"size_mm": [_r(W), _r(H)], "boards": boards, "rails": [[_r(v) for v in rb] for rb in rails]}


def checks(p, cfg, spans, tabs):
    """The plan's evaluation rows: the panel within the fab's maximum, and every tab on a free span."""
    mw, mh = cfg["max_mm"]
    rows = [{"check": "panel size", "value": "%.2f x %.2f mm" % tuple(p["size_mm"]),
             "limit": "%.0f x %.0f mm" % (mw, mh),
             "verdict": "pass" if p["size_mm"][0] <= mw + 1e-9 and p["size_mm"][1] <= mh + 1e-9 else "fail"}]
    off = [t for t in tabs if not any(s <= t["at"] - t["width"] / 2 + 1e-9 and t["at"] + t["width"] / 2 <= e + 1e-9
                                      for s, e in spans.get(t["edge"], []))]
    rows.append({"check": "tabs on free spans", "value": "%d of %d" % (len(tabs) - len(off), len(tabs)),
                 "limit": "every tab", "verdict": "fail" if off else "pass"})
    return rows


def kicad_layer(name, copper):
    """A stack-up copper layer (L1 … Ln, from the front) as KiCad names it."""
    n = int(name[1:])
    return "F.Cu" if n == 1 else "B.Cu" if n == copper else "In%d.Cu" % (n - 1)


def coupon_geometry(cls, copper):
    """A TDR coupon's geometry from a stack-up class (odw stackup's [[class]]): the signal layer, the reference
    planes, the layers between them (cut out under the line by cutout_um, which such a class must give), the
    width, the pair gap and the same-layer ground gap, in KiCad's layer names and mm."""
    n = int(cls["layer"][1:])
    between = sorted({k for r in cls["reference"] for k in range(min(n, int(r[1:])) + 1, max(n, int(r[1:])))})
    if between and not cls.get("cutout_um"):
        raise ValueError("class %s: layers between the line and its reference need cutout_um" % cls["name"])
    return {"name": cls["name"], "diff": cls["type"] == "diff", "layer": kicad_layer(cls["layer"], copper),
            "refs": [kicad_layer(r, copper) for r in cls["reference"]],
            "cut": [kicad_layer("L%d" % k, copper) for k in between],
            "width_mm": cls["width_um"] / 1000.0, "gap_mm": cls.get("gap_um", 0) / 1000.0,
            "cutout_mm": cls.get("cutout_um", 0) / 1000.0, "coplanar_mm": cls.get("coplanar_gap_um", 0) / 1000.0}


def place_coupons(lay, cfg, geoms):
    """The coupons along the rails, one after another from the first rail's top, keep_mm off each rail end: each
    takes length_mm between its end vias plus end_mm beyond each, gap_mm apart. Returns the placed coupons (rail,
    the rail's centre line, the vias' two positions along it) and the check row."""
    c = cfg["coupons"]
    span = c["length_mm"] + 2 * c["end_mm"]
    placed = []
    rails = lay["rails"]
    lr = cfg["rails"]["sides"] == "lr"
    i, top = 0, None
    for g in geoms:
        while i < len(rails):
            rb = rails[i]
            lo, hi = (rb[1], rb[3]) if lr else (rb[0], rb[2])
            top = hi - c["keep_mm"] if top is None else top
            if top - span >= lo + c["keep_mm"] - 1e-9:
                break
            i, top = i + 1, None
        if i == len(rails):
            break
        rb = rails[i]
        mid = (rb[0] + rb[2]) / 2 if lr else (rb[1] + rb[3]) / 2
        placed.append(dict(g, rail=i, x=_r(mid), y0=_r(top - span + c["end_mm"]), y1=_r(top - c["end_mm"])))
        top -= span + c["gap_mm"]
    check = {"check": "TDR coupons on the rails", "value": "%d of %d" % (len(placed), len(geoms)),
             "limit": "every class", "verdict": "pass" if len(placed) == len(geoms) else "fail"}
    return {"placed": placed, "check": check}


def break_tab_areas(facts, tabs, grow, steps=8):
    """Each tab's BREAK_TAB area in the board frame: the tab's length on the outline grown by `grow` into the
    board (a half stadium: a rectangle `grow` deep with a quarter disc at each end), so that a part whose box
    meets it lies within `grow` of the tab. `steps` segments per quarter disc."""
    x0, y0, x1, y1 = facts["board"]["outline"]
    put = {"left": lambda u, v: [x0 + v, u], "right": lambda u, v: [x1 - v, u],
           "top": lambda u, v: [u, y1 - v], "bottom": lambda u, v: [u, y0 + v]}
    out = []
    for t in tabs:
        a0, a1 = t["at"] - t["width"] / 2, t["at"] + t["width"] / 2
        local = [(a0 - grow, 0.0), (a1 + grow, 0.0)]
        local += [(a1 + grow * math.cos(math.pi / 2 * i / steps), grow * math.sin(math.pi / 2 * i / steps))
                  for i in range(1, steps + 1)]
        local += [(a0 - grow * math.sin(math.pi / 2 * i / steps), grow * math.cos(math.pi / 2 * i / steps))
                  for i in range(0, steps)]
        out.append({"edge": t["edge"], "at": t["at"], "polygon": [[_r(c) for c in put[t["edge"]](u, v)] for u, v in local]})
    return out


def coverage(classes, used, omit):
    """Every impedance class of the stack-up carries a coupon or is omitted with a reason."""
    unknown = [c for c in list(used) + list(omit) if c not in classes]
    if unknown:
        raise ValueError("coupons: no class %s in the stack-up" % ", ".join(unknown))
    loose = [c for c in classes if c not in used and c not in omit]
    check = {"check": "TDR coupon classes", "limit": "every class: a coupon or a reason",
             "value": ("%s without a coupon or a reason" % ", ".join(loose)) if loose else
             "%d coupons, %d omitted with a reason" % (len(used), len(omit)), "verdict": "fail" if loose else "pass"}
    return {"omitted": [{"class": c, "why": omit[c]} for c in classes if c in omit], "check": check}


OPPOSITE = {"left": "right", "right": "left", "top": "bottom", "bottom": "top"}


def landing(tabs, spans, cfg):
    """Where each tab's far end joins: the rail on the rails' sides; on the other sides the next board's facing
    edge, where the tab must fall on a free span too (the same board turned the same way); with no next board
    it joins nothing (KiKit drops it)."""
    g, rail = cfg["boards"], cfg["rails"]["sides"]
    bad = []
    for t in tabs:
        e = t["edge"]
        if (rail == "lr" and e in ("left", "right")) or (rail == "tb" and e in ("top", "bottom")):
            continue
        n = g["rows"] if e in ("top", "bottom") else g["cols"]
        far = any(s <= t["at"] - t["width"] / 2 + 1e-9 and t["at"] + t["width"] / 2 <= f + 1e-9
                  for s, f in spans.get(OPPOSITE[e], []))
        if n < 2:
            bad.append("%s %.2f: no board or rail to join" % (e, t["at"]))
        elif not far:
            bad.append("%s %.2f: the next board's %s edge has no span there" % (e, t["at"], OPPOSITE[e]))
    return {"check": "tabs land on a rail or a free span", "value": "; ".join(bad) or "%d of %d" % (len(tabs), len(tabs)),
            "limit": "every tab", "verdict": "fail" if bad else "pass"}
