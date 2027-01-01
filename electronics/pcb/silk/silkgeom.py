"""Silk geometry without KiCad: the clearance of a silk stroke to pad boxes, and the parts of a line
or circle that keep it (CRAFT-07). Pure Python, so the tests run without pcbnew.

A stroke of width w keeps clearance c from copper when every point of its centre line stands at
least c + w / 2 from it. Copper is an axis-aligned box (x0, y0, x1, y1) in mm, the copper for a
rectangle at 0 or 90 degrees and larger for a rounded or turned pad, or a circle (cx, cy, r), a via's
land: a kept piece never comes closer than the clearance. Moved from the T1 main board's placement
tool (board/hardware/main-board/pcb/silkgeom.py), circles added.
"""
from __future__ import annotations

import math

STEP = 0.005          # sampling step along a stroke (mm)


def point_box(px, py, b):
    """Distance from a point to a box (x0, y0, x1, y1) or a circle (cx, cy, r), 0 inside it."""
    if len(b) == 3:
        return max(math.hypot(px - b[0], py - b[1]) - b[2], 0.0)
    dx = max(b[0] - px, 0.0, px - b[2])
    dy = max(b[1] - py, 0.0, py - b[3])
    return math.hypot(dx, dy)


def _runs(ok):
    """Index runs [i, j] of consecutive True values."""
    runs, start = [], None
    for i, v in enumerate(ok):
        if v and start is None:
            start = i
        if not v and start is not None:
            runs.append((start, i - 1))
            start = None
    if start is not None:
        runs.append((start, len(ok) - 1))
    return runs


def _ok(x, y, need, boxes, inside, half):
    if inside is not None and not (inside[0] + half <= x <= inside[2] - half and inside[1] + half <= y <= inside[3] - half):
        return False
    return all(point_box(x, y, bx) >= need - 1e-9 for bx in boxes)


def line_keep(a, b, width, boxes, clearance, min_len, inside=None):
    """Pieces [(start, end)] of the line a-b whose stroke keeps `clearance` from every box.

    Returns [(a, b)] unchanged when the whole line keeps it, [] when nothing of `min_len` or more
    is left. End points of a cut piece sit on the last sample that keeps the clearance. With
    `inside` (a box), the stroke also stays inside it, its half width included."""
    need = clearance + width / 2.0
    length = math.dist(a, b)
    n = max(int(math.ceil(length / STEP)), 1)
    pts = [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n + 1)]
    ok = [_ok(x, y, need, boxes, inside, width / 2.0) for x, y in pts]
    if all(ok):
        return [(a, b)]
    out = []
    for i, j in _runs(ok):
        if math.dist(pts[i], pts[j]) >= min_len:
            out.append((pts[i], pts[j]))
    return out


def circle_keep(c, r, width, boxes, clearance, min_len, inside=None):
    """Arcs [(start_deg, end_deg)] of a circle whose stroke keeps the clearance; None if all of it."""
    need = clearance + width / 2.0
    n = max(int(math.ceil(2 * math.pi * r / STEP)), 16)
    angs = [360.0 * i / n for i in range(n)]
    ok = [_ok(c[0] + r * math.cos(math.radians(t)), c[1] + r * math.sin(math.radians(t)), need, boxes, inside,
              width / 2.0) for t in angs]
    if all(ok):
        return None
    if not any(ok):
        return []
    k = ok.index(False)                 # rotate so the list starts at a gap: runs never wrap
    order = list(range(k, n)) + list(range(0, k))
    runs = _runs([ok[i] for i in order])
    arcs = []
    for i, j in runs:
        t0, t1 = angs[order[i]], angs[order[j]]
        span = (t1 - t0) % 360.0
        if math.radians(span) * r >= min_len:
            arcs.append((t0, t0 + span))
    return arcs
