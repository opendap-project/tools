"""A land's silk at the craft width, clear of copper and inside its courtyard (CRAFT-05, CRAFT-07, CRAFT-13).

`normalise(text)` rewrites a footprint (.kicad_mod text, or one footprint form of a .kicad_pcb, KiCad 10
format): every unfilled silk stroke is at least WIDTH wide; a horizontal or vertical line outside the
courtyard moves inside it; and each line, rectangle, polygon and circle keeps only the parts whose stroke
stands CLEARANCE from every copper pad of the land, from the extra copper the caller gives (a board's vias
and its other footprints' pads, in the footprint's own frame) and lies inside its courtyard. Pieces shorter
than MIN_LEN are dropped. When clipping would leave no pin-1 or polarity mark (CRAFT-13, tools' craft
`pin1.next_to_pin1`) where the land had one, the marks are kept whole. Arcs are only widened. Silk on
either side is handled against its side's courtyard and fabrication outline. The result is stable:
normalise(normalise(t)) == normalise(t).

Moved from the T1 main board's placement tool (board/hardware/main-board/pcb/silklands.py), which first
drew this policy; the board's stock-library copying stays with the board. Pure Python 3.9+.
"""
from __future__ import annotations

import math
import os
import re
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "craft"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "core", "kicad"))
import pin1  # noqa: E402  CRAFT-13's geometry
import sexpr  # noqa: E402
from silkgeom import circle_keep, line_keep  # noqa: E402

WIDTH = 0.15            # CRAFT-05; the prototype fab's legend minimum
CLEARANCE = 0.15        # CRAFT-07, silk to pads and via lands
MIN_LEN = 0.15          # a piece shorter than this is dropped
SILK = {"F": ("F.SilkS", "F.Silkscreen"), "B": ("B.SilkS", "B.Silkscreen")}

_ITEM = re.compile(r"\((fp_line|fp_circle|fp_arc|fp_rect|fp_poly|pad)[\s(]")


def balanced(text, start):
    """The end index (exclusive) of the S-expression that opens at text[start]."""
    depth, i, instr = 0, start, False
    while i < len(text):
        c = text[i]
        if instr:
            if c == "\\":
                i += 1
            elif c == '"':
                instr = False
        elif c == '"':
            instr = True
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    raise ValueError("unbalanced S-expression")


def num(v):
    s = ("%.4f" % v).rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def xy(node, name):
    k = sexpr.kid(node, name)
    return (float(k[1]), float(k[2])) if k is not None else None


def items(text):
    """The footprint's own items: (kind, start, end, parsed), kind one of the strokes or "pad"."""
    out, depth, i, instr = [], 0, 0, False
    while i < len(text):
        c = text[i]
        if instr:
            if c == "\\":
                i += 2
                continue
            instr = c != '"'
        elif c == '"':
            instr = True
        elif c == "(":
            m = _ITEM.match(text, i) if depth == 1 else None
            if m:
                end = balanced(text, i)
                out.append((m.group(1), i, end, sexpr.parse(text[i:end])))
                i = end
                continue
            depth += 1
        elif c == ")":
            depth -= 1
        i += 1
    return out


def layer(node):
    return sexpr.val(node, "layer", "")


def width(node):
    st = sexpr.kid(node, "stroke")
    return float(sexpr.val(st, "width", 0)) if st is not None else 0.0


def filled(node):
    return sexpr.val(node, "fill", "no") not in ("no", "none")


def pad_box(node, turn=0.0):
    """Axis-aligned box of a copper pad in the footprint's frame, None for a pad without copper. A board
    file writes a pad's angle with its footprint's added: `turn` is that footprint angle."""
    layers = sexpr.kid(node, "layers") or []
    if not any(str(lay).endswith(".Cu") for lay in layers[1:]):
        return None
    at = sexpr.kid(node, "at")
    x, y = float(at[1]), float(at[2])
    rot = math.radians((float(at[3]) if len(at) > 3 else 0.0) - turn)
    w, h = (float(v) for v in sexpr.kid(node, "size")[1:3])
    hw = abs(w / 2 * math.cos(rot)) + abs(h / 2 * math.sin(rot))
    hh = abs(w / 2 * math.sin(rot)) + abs(h / 2 * math.cos(rot))
    return (x - hw, y - hh, x + hw, y + hh)


def bbox_of(node):
    pts = [p for p in (xy(node, k) for k in ("start", "end", "mid")) if p]
    c = xy(node, "center")
    if c:
        r = math.dist(c, xy(node, "end"))
        pts = [(c[0] - r, c[1] - r), (c[0] + r, c[1] + r)]
    pk = sexpr.kid(node, "pts")
    if pk is not None:
        pts += [(float(k[1]), float(k[2])) for k in sexpr.kids(pk, "xy")]
    return (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))


def _union(boxes):
    if not boxes:
        return None
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def courtyard(its, side="F"):
    return _union([bbox_of(n) for kind, _s, _e, n in its if kind != "pad" and layer(n) == side + ".CrtYd"])


def fab_body(its, side="F"):
    """The part's body for CRAFT-13: its fabrication outline's box, else its courtyard's."""
    return _union([bbox_of(n) for kind, _s, _e, n in its if kind != "pad" and layer(n) == side + ".Fab"]) \
        or courtyard(its, side)


def needs(text):
    """True when a silk stroke of this land is narrower than WIDTH."""
    return any(kind != "pad" and layer(n) in SILK["F"] + SILK["B"] and not filled(n) and 0 < width(n) < WIDTH - 1e-9
               for kind, _s, _e, n in items(text))


def _uid(node, k):
    u = sexpr.val(node, "uuid")
    return ' (uuid "%s")' % uuid.uuid5(uuid.NAMESPACE_URL, "opendap-silk:%s:%d" % (u, k)) if u else ""


def _line(a, b, w, lay, tail):
    return '(fp_line (start %s %s) (end %s %s) (stroke (width %s) (type solid)) (layer "%s")%s)' % (
        num(a[0]), num(a[1]), num(b[0]), num(b[1]), num(w), lay, tail)


def _arc(c, r, t0, t1, w, lay, tail):
    p = [(c[0] + r * math.cos(math.radians(t)), c[1] + r * math.sin(math.radians(t))) for t in (t0, (t0 + t1) / 2, t1)]
    return '(fp_arc (start %s %s) (mid %s %s) (end %s %s) (stroke (width %s) (type solid)) (layer "%s")%s)' % (
        num(p[0][0]), num(p[0][1]), num(p[1][0]), num(p[1][1]), num(p[2][0]), num(p[2][1]), num(w), lay, tail)


def _pull_in(a, b, w, inside):
    """A horizontal or vertical line whose stroke lies outside `inside` across its run, moved in."""
    if inside is None:
        return (a, b)
    h = w / 2.0
    for k in (0, 1):                       # k = 0: a vertical line (constant x); 1: horizontal
        if abs(a[k] - b[k]) < 1e-9:
            lo, hi = inside[k] + h, inside[k + 2] - h
            v = min(max(a[k], lo), hi) if lo <= hi else a[k]
            if v != a[k]:
                a, b = list(a), list(b)
                a[k] = b[k] = v
                return (tuple(a), tuple(b))
    return (a, b)


def _rewrite(kind, node, copper, inside):
    """New text for one silk stroke, or None to keep it as it is (beyond its width)."""
    w = max(width(node), WIDTH)
    lay = layer(node)
    segs = []
    if kind == "fp_line":
        segs = [_pull_in(xy(node, "start"), xy(node, "end"), w, inside)]
    elif kind == "fp_rect":
        (x0, y0), (x1, y1) = xy(node, "start"), xy(node, "end")
        segs = [((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))]
    elif kind == "fp_poly":
        pts = [(float(k[1]), float(k[2])) for k in sexpr.kids(sexpr.kid(node, "pts"), "xy")]
        segs = list(zip(pts, pts[1:] + pts[:1]))
    if segs:
        kept = [line_keep(a, b, w, copper, CLEARANCE, MIN_LEN, inside) for a, b in segs]
        if kind == "fp_line" and kept[0] == [(xy(node, "start"), xy(node, "end"))] and width(node) >= WIDTH - 1e-9:
            return None
        out, k = [], 0
        for pieces in kept:
            for a, b in pieces:
                out.append(_line(a, b, w, lay, _uid(node, k)))
                k += 1
        if kind == "fp_poly" and len(out) == len(segs) and all(len(p) == 1 and p[0] == s for p, s in zip(kept, segs)) \
                and width(node) >= WIDTH - 1e-9:
            return None                     # a closed outline kept whole stays one polygon
        return out
    if kind == "fp_circle":
        c, e = xy(node, "center"), xy(node, "end")
        r = math.dist(c, e)
        arcs = circle_keep(c, r, w, copper, CLEARANCE, MIN_LEN, inside)
        if arcs is None:
            if width(node) >= WIDTH - 1e-9:
                return None
            return ['(fp_circle (center %s %s) (end %s %s) (stroke (width %s) (type solid)) (fill no) (layer "%s")%s)'
                    % (num(c[0]), num(c[1]), num(e[0]), num(e[1]), num(w), lay, _uid(node, 0))]
        return [_arc(c, r, t0, t1, w, lay, _uid(node, i)) for i, (t0, t1) in enumerate(arcs)]
    return None       # fp_arc: widened in place


def _centre(bx):
    return ((bx[0] + bx[2]) / 2, (bx[1] + bx[3]) / 2)


def normalise(text, extra=(), turn=0.0):
    """The land with its silk at WIDTH, clipped clear of copper and inside its courtyard.

    extra: more copper in the footprint's frame (boxes, or circles (cx, cy, r)), one list for both sides or a
    dict {"F": [...], "B": [...]} of the copper each side's silk must clear; turn: the footprint's angle
    when `text` is a footprint form of a board file (its pads' angles include it)."""
    its = items(text)
    pads = [(n, pad_box(n, turn)) for kind, _s, _e, n in its if kind == "pad"]
    pads = [(n, b) for n, b in pads if b]
    own = [b for _n, b in pads]
    lands = [(str(n[1]), b) for n, b in pads]
    nums = {n for n, _ in lands}
    first = "1" if "1" in nums else "A1" if "A1" in nums else None
    plan, had, has = [], {}, {}
    for side in ("F", "B"):
        cy, body = courtyard(its, side), fab_body(its, side)
        copper = own + list(extra.get(side, ()) if isinstance(extra, dict) else extra)

        def marking(bx, body=body):
            return first is not None and len(lands) > 1 and body is not None and \
                pin1.next_to_pin1(_centre(bx), body, lands, first)

        for kind, s, e, node in its:
            if kind == "pad" or layer(node) not in SILK[side]:
                continue
            mark = marking(bbox_of(node))
            had[side] = had.get(side, False) or mark
            if filled(node) or width(node) <= 0:
                has[side] = has.get(side, False) or mark
                continue
            new = _rewrite(kind, node, copper, cy)
            pieces = [bbox_of(node)] if new is None else [bbox_of(sexpr.parse(t)) for t in new]
            has[side] = has.get(side, False) or any(marking(pb) for pb in pieces)
            plan.append((side, s, e, node, mark, new))
    plan.sort(key=lambda p: p[1])
    out, pos = [], 0
    for side, s, e, node, mark, new in plan:
        if had.get(side) and not has.get(side) and mark:
            new = None                          # clipping would lose the pin-1 mark: keep it whole
        if new is None:
            if width(node) < WIDTH - 1e-9:      # kept whole: widen in place
                seg = re.sub(r"\(width [0-9.]+\)", "(width %s)" % num(WIDTH), text[s:e], count=1)
                out.append(text[pos:s] + seg)
                pos = e
            continue
        if new:
            out.append(text[pos:s] + "\n\t".join(new))
            pos = e
        else:                                   # nothing left: drop the item and its line
            out.append(text[pos:s].rstrip(" \t"))
            pos = e + 1 if text[e:e + 1] == "\n" else e
    out.append(text[pos:])
    return "".join(out)
