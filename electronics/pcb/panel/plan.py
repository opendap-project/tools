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


def tab_spans(facts, rules):
    """The spans of each edge where a tab may sit: off the corners' radius, no MLCC within rules' mlcc_mm of the tab
    (PCB-B-03: a circle round the part's box), no other part within part_mm of the edge; spans under min_span_mm go."""
    b = facts["board"]
    x0, y0, x1, y1 = b["outline"]
    rad = b.get("corner_radius_mm", 0.0)
    out = {}
    for edge in EDGES:
        lo, hi = (y0, y1) if edge in ("left", "right") else (x0, x1)
        blocked = []
        for p in facts["parts"]:
            if p.get("box") is None or p["ref"].startswith(tuple(rules.get("skip_prefixes", []))):
                continue
            d = max(_perp(p["box"], edge, b["outline"]), 0.0)
            a0, a1 = _along(p["box"], edge)
            if p["ref"].startswith(tuple(rules["mlcc_prefixes"])) and d < rules["mlcc_mm"]:
                h = math.sqrt(rules["mlcc_mm"] ** 2 - d ** 2)
                blocked.append((a0 - h, a1 + h))
            elif d < rules["part_mm"]:
                blocked.append((a0, a1))
        spans, at = [], lo + rad
        for s, e in sorted(blocked):
            if s > at:
                spans.append([at, min(s, hi - rad)])
            at = max(at, e)
        if at < hi - rad:
            spans.append([at, hi - rad])
        out[edge] = [[_r(s), _r(e)] for s, e in spans if e - s >= rules["min_span_mm"] - 1e-9]
    return out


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
            if m and (step < width or step < width / 2):
                raise ValueError("edge %s: %d tab(s) of %.2f mm do not fit the span %.2f to %.2f" % (edge, m, width, s, e))
            ats += [_r(s + step * (i + 1)) for i in range(m)]
        tabs += [{"edge": edge, "at": a, "width": width} for a in sorted(ats)]
    return tabs


def layout(facts, cfg):
    """The panel: a grid of boards and rails on two opposite sides ("lr" or "tb"). Returns the boards' centres, the
    rails' boxes and the size. The rails' fiducials and tooling holes are KiKit's (build.py)."""
    x0, y0, x1, y1 = facts["board"]["outline"]
    w, h = x1 - x0, y1 - y0
    g, r = cfg["boards"], cfg["rails"]
    gw = g["cols"] * w + (g["cols"] - 1) * g["space_mm"]
    gh = g["rows"] * h + (g["rows"] - 1) * g["space_mm"]
    boards = [[_r(-gw / 2 + w / 2 + c * (w + g["space_mm"])), _r(-gh / 2 + h / 2 + k * (h + g["space_mm"]))]
              for k in range(g["rows"]) for c in range(g["cols"])]
    rw = r["width_mm"]
    if r["sides"] == "lr":
        W, H = gw + 2 * rw, gh
        rails = [[-W / 2, -H / 2, -gw / 2, H / 2], [gw / 2, -H / 2, W / 2, H / 2]]
    else:
        W, H = gw, gh + 2 * rw
        rails = [[-W / 2, -H / 2, W / 2, -gh / 2], [-W / 2, gh / 2, W / 2, H / 2]]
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
