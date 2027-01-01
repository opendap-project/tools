"""A board's silk clear of its vias and of every footprint's copper (CRAFT-05, CRAFT-07, CRAFT-13).

`clip(text)` runs `lands.normalise` on every footprint of a .kicad_pcb (KiCad 10 format) with the board's
copper in that footprint's frame: the via lands (circles, grown where CRAFT-07's 0.30 mm from the hole
reaches farther than 0.15 mm from the land) and the other footprints' pads (boxes), each on
the side whose silk it meets (a via on that side's outer copper, a pad with copper there). So a footprint's
silk ends up at the craft width, inside its courtyard and CLEARANCE from its own pads, its neighbours' pads
and the vias the routing put under it. Board-level silk (gr_* and texts) is left as it is: the caller
places it. The board's footprints then differ from their library copies in their silk only. Stable:
clip(clip(t)) == clip(t). Pure Python 3.9+.
"""
from __future__ import annotations

import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lands  # noqa: E402
import sexpr  # noqa: E402  (lands put core/kicad on the path)

HOLE = 0.30       # CRAFT-07's DRC form: silk 0.30 mm from a via's hole (its rule row), met with the land's 0.15
REACH = 1.0       # copper farther than this beyond a footprint's own extent cannot meet its silk
_FOOTPRINT = re.compile(r"\(footprint[\s\"]")


def _at(node):
    a = sexpr.kid(node, "at")
    return float(a[1]), float(a[2]), (float(a[3]) if len(a) > 3 else 0.0)


def to_board(at, x, y):
    fx, fy, fa = at
    c, s = math.cos(math.radians(fa)), math.sin(math.radians(fa))
    return fx + x * c + y * s, fy - x * s + y * c


def to_local(at, x, y):
    fx, fy, fa = at
    c, s = math.cos(math.radians(fa)), math.sin(math.radians(fa))
    dx, dy = x - fx, y - fy
    return dx * c - dy * s, dx * s + dy * c


def _sides(layers):
    layers = [str(x) for x in layers[1:]]
    return {s for s in ("F", "B") if "%s.Cu" % s in layers or "*.Cu" in layers}


def footprints(text):
    """Spans (start, end) of the board's footprint forms."""
    out, i = [], 0
    for m in _FOOTPRINT.finditer(text):
        if m.start() < i:
            continue
        end = lands.balanced(text, m.start())
        out.append((m.start(), end))
        i = end
    return out


def copper(tree):
    """The board's copper: vias [(side set, x, y, r)] and pads [(footprint index, side set, x, y, w, h, angle)]."""
    vias = []
    for v in sexpr.kids(tree, "via"):
        x, y, _ = _at(v)
        land, hole = float(sexpr.val(v, "size")) / 2, float(sexpr.val(v, "drill", 0)) / 2
        vias.append((_sides(sexpr.kid(v, "layers") or ["layers"]), x, y, max(land, hole + HOLE - lands.CLEARANCE)))
    pads = []
    for k, fp in enumerate(sexpr.kids(tree, "footprint")):
        at = _at(fp)
        for pad in sexpr.kids(fp, "pad"):
            sides = _sides(sexpr.kid(pad, "layers") or ["layers"])
            if not sides:
                continue
            px, py, pa = _at(pad)
            w, h = (float(v) for v in sexpr.kid(pad, "size")[1:3])
            pads.append((k, sides, *to_board(at, px, py), w, h, pa))
    return vias, pads


def _extent(fp_text):
    its = lands.items(fp_text)
    boxes = [lands.bbox_of(n) for kind, _s, _e, n in its if kind != "pad"]
    boxes += [b for kind, _s, _e, n in its if kind == "pad" for b in [lands.pad_box(n)] if b]
    return max((max(abs(v) for v in b) for b in boxes), default=0.0)


def extra_for(k, at, radius, vias, pads):
    """The copper of the board outside footprint k, in its frame, per side."""
    out = {"F": [], "B": []}
    lim = radius + REACH
    for sides, x, y, r in vias:
        lx, ly = to_local(at, x, y)
        if math.hypot(lx, ly) <= lim + r:
            for s in sides:
                out[s].append((lx, ly, r))
    for j, sides, x, y, w, h, pa in pads:
        if j == k:
            continue
        lx, ly = to_local(at, x, y)
        if math.hypot(lx, ly) > lim + max(w, h):
            continue
        rot = math.radians(pa - at[2])
        hw = abs(w / 2 * math.cos(rot)) + abs(h / 2 * math.sin(rot))
        hh = abs(w / 2 * math.sin(rot)) + abs(h / 2 * math.cos(rot))
        for s in sides:
            out[s].append((lx - hw, ly - hh, lx + hw, ly + hh))
    return out


def clip(text):
    """The board text with every footprint's silk normalised against the board's copper."""
    tree = sexpr.parse(text)
    vias, pads = copper(tree)
    out, pos = [], 0
    for k, (s, e) in enumerate(footprints(text)):
        fp_text = text[s:e]
        at = _at(sexpr.parse(fp_text))
        new = lands.normalise(fp_text, extra_for(k, at, _extent(fp_text), vias, pads), turn=at[2])
        out.append(text[pos:s] + new)
        pos = e
    out.append(text[pos:])
    return "".join(out)
