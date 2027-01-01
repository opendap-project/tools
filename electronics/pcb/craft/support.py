"""CRAFT-203's geometry, pure Python: is a part's courtyard supported by a stiffener?

The courtyard is the drawn line (KiCad's courtyard box carries half the line's width beyond it); only the part of it
on the board counts, since no stiffener can follow a courtyard's corner past a rounded board corner; one stiffener
shape holds all of it, and a point on a stiffener's edge counts as inside. Lengths in mm, any one frame.
"""

TOL = 0.01              # 10 um: an arc drawn by two tools as different chords still meets


def drawn(box, width):
    """A courtyard line's box less half its line width on every side: the line's centre is the courtyard."""
    h = width / 2
    return (round(box[0] + h, 6), round(box[1] + h, 6), round(box[2] - h, 6), round(box[3] - h, 6))


def clip(poly, box):
    """The polygon clipped to an axis-aligned box (x0, y0, x1, y1): Sutherland-Hodgman, the box being convex."""
    def cut(pts, keep, cross):
        out = []
        for i, q in enumerate(pts):
            p = pts[i - 1]
            if keep(q):
                if not keep(p):
                    out.append(cross(p, q))
                out.append(q)
            elif keep(p):
                out.append(cross(p, q))
        return out

    def at_x(x):
        return lambda p, q: (x, p[1] + (q[1] - p[1]) * (x - p[0]) / (q[0] - p[0]))

    def at_y(y):
        return lambda p, q: (p[0] + (q[0] - p[0]) * (y - p[1]) / (q[1] - p[1]), y)

    x0, y0, x1, y1 = box
    pts = list(poly)
    for keep, cross in ((lambda p: p[0] >= x0, at_x(x0)), (lambda p: p[0] <= x1, at_x(x1)),
                        (lambda p: p[1] >= y0, at_y(y0)), (lambda p: p[1] <= y1, at_y(y1))):
        pts = cut(pts, keep, cross) if pts else pts
    return [(round(x, 6), round(y, 6)) for x, y in pts]


def on_edge(pt, a, b, tol=TOL):
    (x, y), (ax, ay), (bx, by) = pt, a, b
    dx, dy = bx - ax, by - ay
    n = (dx * dx + dy * dy) ** 0.5 or 1.0
    if abs(dx * (y - ay) - dy * (x - ax)) / n > tol:
        return False
    return min(ax, bx) - tol <= x <= max(ax, bx) + tol and min(ay, by) - tol <= y <= max(ay, by) + tol


def inside(pt, poly, tol=TOL):
    """pt inside the polygon or on its edge (within tol)."""
    x, y = pt
    c = False
    for i in range(len(poly)):
        a, b = poly[i - 1], poly[i]
        if on_edge(pt, a, b, tol):
            return True
        (x1, y1), (x2, y2) = b, a
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            c = not c
    return c


def supported(box, stiffeners, board=None):
    """The courtyard box (its part on the board outline `board`, when given) inside one stiffener polygon."""
    x0, y0, x1, y1 = box
    pts = clip(board, box) if board else [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    if not pts:
        return True
    return any(all(inside(p, s) for p in pts) for s in stiffeners)
