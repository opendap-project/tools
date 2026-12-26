"""Floorplan geometry: rectangles (x0, y0, x1, y1) in mm, zone areas per board side. Python 3.9, no KiCad.

A zone is a list of {rect, layers}: layers absent (every copper layer), "front" (the front layers only),
"back" (the back layer only), "not_back" (every layer but the back) or "inner_back" (every layer but the
front ones). Side "F" counts what reaches the front, "B" what reaches the back.
"""

FRONT_ONLY = ("front",)
BACK_ONLY = ("inner_back", "back")


def rect_area(r):
    return max(0.0, r[2] - r[0]) * max(0.0, r[3] - r[1])


def overlap(a, b):
    return rect_area((max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])))


def _on_side(layers, side):
    if side == "B":
        return layers not in ("front", "not_back")
    return layers not in BACK_ONLY


def zone_area(zone, side, holes, keepout):
    """Area of a zone on one side (mm²), less a square ring of half-size keepout around each hole."""
    tot = 0.0
    for part in zone:
        if _on_side(part.get("layers"), side):
            tot += rect_area(part["rect"])
    for hx, hy in holes:
        ring = (hx - keepout, hy - keepout, hx + keepout, hy + keepout)
        for part in zone:
            if _on_side(part.get("layers"), side):
                tot -= overlap(part["rect"], ring)
    return tot


def back_split(zone, pocket):
    """A zone's back area split into the part under the pocket and the rest (the bands)."""
    under = band = 0.0
    for part in zone:
        if part.get("layers") in ("front", "not_back"):
            continue
        a = rect_area(part["rect"])
        p = overlap(part["rect"], pocket)
        under += p
        band += a - p
    return under, band
