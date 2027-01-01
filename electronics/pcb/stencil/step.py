"""Step stencil keep-out: every aperture on a stepped part's side keeps a distance from the part's step pocket.

A stepped part (a step-down over fine-pitch parts) prints at the step's thickness inside a pocket. The pocket's edge
sits K from the part's outermost apertures (K1: step edge to the nearest aperture inside the step), and an aperture
outside the step keeps K from that edge too, so it keeps 2K from the part's apertures: `keepout` lists every other
aperture on the same side closer than 2K to a stepped part's aperture extent, as fail (under K: the pocket edge cannot
be placed between them) or warn (K to 2K: the edge fits, with less than K on the outer side; that outer figure is
taken as K, UNVERIFIED).

K defaults to 36 x the step depth: IPC-7525's step-stencil figure as secondary sources quote it (K1 0.36 mm for a
0.010 mm step, 0.90 mm for 0.025 mm); the standard's text was not read (UNVERIFIED), and other quotes of it give
more (1.08 mm). Give --keepout to use the house's figure.
"""


def default_keepout(t, step_t):
    """36 x the step depth, mm."""
    return round(36.0 * abs(t - step_t), 4)


def extent(rows):
    """The box around a part's apertures: (x0, y0, x1, y1)."""
    return (min(r["cx"] - r["hx"] for r in rows), min(r["cy"] - r["hy"] for r in rows),
            max(r["cx"] + r["hx"] for r in rows), max(r["cy"] + r["hy"] for r in rows))


def gap(box, r):
    """The distance between a box and an aperture's box, mm (0 when they overlap)."""
    dx = max(box[0] - (r["cx"] + r["hx"]), (r["cx"] - r["hx"]) - box[2], 0.0)
    dy = max(box[1] - (r["cy"] + r["hy"]), (r["cy"] - r["hy"]) - box[3], 0.0)
    return (dx * dx + dy * dy) ** 0.5


def keepout(rows, refs, k):
    """Each aperture closer than 2K to a stepped part's extent, on that part's side, not itself stepped."""
    out = []
    for ref in sorted(refs):
        own = [r for r in rows if r["ref"] == ref]
        if not own:
            raise ValueError(f"no paste aperture on {ref}")
        box = extent(own)
        for side in sorted({r["side"] for r in own}):
            for r in rows:
                if r["side"] != side or r["ref"] in refs:
                    continue
                g = gap(box, r)
                if g < 2 * k - 1e-9:
                    out.append({"stepped": ref, "near": r["ref"], "pad": r["pad"], "footprint": r["footprint"],
                                "gap": round(g, 4), "result": "fail" if g < k - 1e-9 else "warn"})
    return sorted(out, key=lambda e: (e["gap"], e["stepped"], e["near"], e["pad"]))


# Step pockets: rectangles on one side. An aperture inside prints at the step's thickness; the keep-out holds only at
# the boundary: K to every aperture inside (K1) and outside it; an aperture across the boundary cannot print.

def parse_pocket(spec):
    """`F:X0,Y0,X1,Y1` or `B:...` (board mm) or `auto:REF[,REF...]`."""
    head, _, body = spec.partition(":")
    if head == "auto":
        refs = [r for r in body.split(",") if r]
        if not refs:
            raise ValueError(f"pocket {spec}: auto needs references")
        return {"side": None, "rect": None, "refs": refs}
    if head not in ("F", "B"):
        raise ValueError(f"pocket {spec}: F:X0,Y0,X1,Y1, B:X0,Y0,X1,Y1 or auto:REF,...")
    try:
        x0, y0, x1, y1 = (float(v) for v in body.split(","))
    except ValueError:
        raise ValueError(f"pocket {spec}: four numbers, X0,Y0,X1,Y1") from None
    if x1 <= x0 or y1 <= y0:
        raise ValueError(f"pocket {spec}: X0 < X1 and Y0 < Y1")
    return {"side": head, "rect": (x0, y0, x1, y1), "refs": []}


def _box(r):
    return (r["cx"] - r["hx"], r["cy"] - r["hy"], r["cx"] + r["hx"], r["cy"] + r["hy"])


def _within(rect, b):
    return rect[0] <= b[0] + 1e-9 and rect[1] <= b[1] + 1e-9 and b[2] <= rect[2] + 1e-9 and b[3] <= rect[3] + 1e-9


def auto_pocket(rows, refs, k, limit=10000):
    """The smallest rectangle round the parts' apertures, K clear of them, grown by every aperture closer than K to
    its boundary (that aperture plus K) until the boundary clears K on both sides."""
    own = [r for r in rows if r["ref"] in refs]
    if not own:
        raise ValueError(f"no paste aperture on {', '.join(refs)}")
    sides = {r["side"] for r in own}
    if len(sides) != 1:
        raise ValueError(f"pocket over {', '.join(refs)}: the parts are on both sides")
    side = sides.pop()
    b = extent(own)
    rect = [b[0] - k, b[1] - k, b[2] + k, b[3] + k]
    for _ in range(limit):
        grown = False
        for r in rows:
            if r["side"] != side:
                continue
            b = _box(r)
            if _within(rect, b):
                near = min(b[0] - rect[0], b[1] - rect[1], rect[2] - b[2], rect[3] - b[3]) < k - 1e-9
            else:
                near = gap(rect, r) < k - 1e-9
            if near:
                x0, y0, x1, y1 = _box(r)
                rect = [min(rect[0], x0 - k), min(rect[1], y0 - k), max(rect[2], x1 + k), max(rect[3], y1 + k)]
                grown = True
        if not grown:
            return {"side": side, "rect": tuple(round(v, 6) for v in rect), "refs": list(refs)}
    raise ValueError(f"pocket over {', '.join(refs)} did not settle")


def check_pocket(rows, pocket, k):
    """What a pocket holds, its inner clearance, and every aperture that breaks its boundary's keep-out."""
    rect, side = pocket["rect"], pocket["side"]
    inside, issues, inner = [], [], None
    for r in rows:
        if r["side"] != side:
            continue
        b = _box(r)
        if _within(rect, b):
            inside.append((r["ref"], r["pad"]))
            c = min(b[0] - rect[0], b[1] - rect[1], rect[2] - b[2], rect[3] - b[3])
            inner = c if inner is None else min(inner, c)
            if c < k - 1e-9:
                issues.append({"ref": r["ref"], "pad": r["pad"], "where": "inside", "gap": round(c, 4),
                               "result": "fail"})
            continue
        g = gap(rect, r)
        if g == 0.0:
            issues.append({"ref": r["ref"], "pad": r["pad"], "where": "straddles", "gap": 0.0, "result": "fail"})
        elif g < k - 1e-9:
            issues.append({"ref": r["ref"], "pad": r["pad"], "where": "outside", "gap": round(g, 4), "result": "fail"})
    return {"side": side, "rect": rect, "inside": sorted(inside), "inner_clearance": round(inner or 0.0, 4),
            "issues": sorted(issues, key=lambda e: (e["gap"], e["ref"], e["pad"]))}


def lands(pockets, k):
    """Pockets on one side that overlap or touch (merge: draw one pocket over both) and the thick land between two
    pockets narrower than K (warn: no minimum land is published, UNVERIFIED; K is taken as the figure to meet)."""
    out = []
    for i, a in enumerate(pockets):
        for b in pockets[i + 1:]:
            if a["side"] != b["side"]:
                continue
            ax0, ay0, ax1, ay1 = a["rect"]
            bx0, by0, bx1, by1 = b["rect"]
            dx, dy = max(bx0 - ax1, ax0 - bx1, 0.0), max(by0 - ay1, ay0 - by1, 0.0)
            d = round((dx * dx + dy * dy) ** 0.5, 4)
            if d == 0.0:
                out.append({"a": a["spec"], "b": b["spec"], "land": 0.0, "result": "merge"})
            elif d < k - 1e-9:
                out.append({"a": a["spec"], "b": b["spec"], "land": d, "result": "warn"})
    return out
