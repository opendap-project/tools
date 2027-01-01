"""The flex checks of the OpenDAP PCB craft standard (§14, CRAFT-200 to CRAFT-212), for pcb-craft-check.py.

A board takes them when its <project>.craft.toml says `process = "flex"` or `"rigid-flex"` (RFC 0023 §1).
A rigid board gets only CRAFT-200, and only when it draws on a flex role layer. Configuration keys read here:

    process = "flex"              # rigid (default), flex or rigid-flex (CRAFT-200)
    thickness_mm = 0.168          # flex thickness in the bend zones (CRAFT-206)
    coverlay_expansion_mm = 0.05  # the fab's coverlay opening per side (CRAFT-208)
    coverlay_bridge_mm = 0.2032   # the fab's minimum coverlay bridge (CRAFT-208; default from the rules)

Geometry is plain Python on the outlines pcbnew returns, so the module runs on KiCad's Python 3.9.
"""

from __future__ import annotations

import math
import re

import craftrules
import pcbmodel
import support

RULES = craftrules.load()
ROLES = dict(s.split("=", 1) for s in RULES.limit("CRAFT-201", "role_layers"))  # "User.11" -> "F.Stiffener.PI"
STIFFENER_ROLES = [k for k, v in ROLES.items() if ".Stiffener." in v]
BEND_LINES = [k for k, v in ROLES.items() if v == "Bend.Lines"][0]
MARGIN = RULES.limit("CRAFT-205", "bend_margin_mm")
BEND_NAME = re.compile(r"^BEND(\d+)_R([0-9]+(?:\.[0-9]+)?)_A([0-9]+(?:\.[0-9]+)?)_([SD])$")
THICK = re.compile(r"\bt\s*=\s*([0-9]+(?:\.[0-9]+)?)")
MM = 1e6


def lid(board, name):
    return board.GetLayerID(name) if board.GetLayerID(name) >= 0 else getattr(pcbmodel.pcbnew, name.replace(".", "_"))


# --- geometry, in millimetres -------------------------------------------------------------------------------

def inside(pt, poly):
    x, y = pt
    c = False
    for i in range(len(poly)):
        (x1, y1), (x2, y2) = poly[i], poly[i - 1]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            c = not c
    return c


def seg_dist(a, b, c, d):
    """Distance between segments ab and cd (0 when they cross)."""
    def cross(o, p, q):
        return (p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0])
    d1, d2, d3, d4 = cross(c, d, a), cross(c, d, b), cross(a, b, c), cross(a, b, d)
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)):
        return 0.0
    return min(pcbmodel.seg_point_dist(a[0], a[1], c[0], c[1], d[0], d[1]),
               pcbmodel.seg_point_dist(b[0], b[1], c[0], c[1], d[0], d[1]),
               pcbmodel.seg_point_dist(c[0], c[1], a[0], a[1], b[0], b[1]),
               pcbmodel.seg_point_dist(d[0], d[1], a[0], a[1], b[0], b[1]))


def edges(poly):
    return [(poly[i - 1], poly[i]) for i in range(len(poly))]


def seg_poly_dist(a, b, poly):
    if inside(a, poly) or inside(b, poly):
        return 0.0
    return min(seg_dist(a, b, p, q) for p, q in edges(poly))


def poly_poly_dist(p1, p2):
    if any(inside(p, p2) for p in p1) or any(inside(p, p1) for p in p2):
        return 0.0
    return min(seg_poly_dist(a, b, p2) for a, b in edges(p1))


def box_poly(box):
    x0, y0, x1, y1 = box
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def chain(lc):
    return [(lc.CPoint(i).x / MM, lc.CPoint(i).y / MM) for i in range(lc.PointCount())]


def board_outline(board):
    """The board's outline as one polygon (mm), its arcs as KiCad approximates them; None without one."""
    ps = pcbmodel.pcbnew.SHAPE_POLY_SET()
    if not board.GetBoardPolygonOutlines(ps, False) or not ps.OutlineCount():
        return None
    return chain(ps.Outline(0))


def shape_poly(s):
    """A closed shape's outline, or None for an open one (segment, arc, polyline)."""
    pn = pcbmodel.pcbnew
    t = s.GetShape()
    if t == pn.SHAPE_T_RECT:
        return [(c.x / MM, c.y / MM) for c in s.GetRectCorners()]
    if t == pn.SHAPE_T_POLY:
        return chain(s.GetPolyShape().Outline(0))
    if t == pn.SHAPE_T_CIRCLE:
        cx, cy, r = s.GetCenter().x / MM, s.GetCenter().y / MM, s.GetRadius() / MM
        return [(cx + r * math.cos(k * math.pi / 16), cy + r * math.sin(k * math.pi / 16)) for k in range(32)]
    return None


# --- what the board holds on the flex layers ----------------------------------------------------------------

def drawings(board):
    items = list(board.GetDrawings())
    for fp in board.GetFootprints():
        items += list(fp.GraphicalItems())
    return items


def texts(board):
    out = [d for d in board.GetDrawings() if d.GetClass() in ("PCB_TEXT", "PCB_TEXTBOX")]
    for fp in board.GetFootprints():
        out += [t for t in fp.GraphicalItems() if t.GetClass() in ("PCB_TEXT", "PCB_TEXTBOX")]
    return out


def role_items(board):
    """Layer name -> number of items drawn on it, for every role layer."""
    ids = {lid(board, k): k for k in ROLES}
    n = {k: 0 for k in ROLES}
    for d in drawings(board):
        if d.GetLayer() in ids:
            n[ids[d.GetLayer()]] += 1
    return n


def stiffeners(board, c202):
    """Closed stiffener outlines with their thickness; open shapes and missing thickness fail CRAFT-202."""
    ids = {lid(board, k) for k in STIFFENER_ROLES}
    shapes = [d for d in drawings(board) if d.GetLayer() in ids and d.GetClass() == "PCB_SHAPE"]
    labels = [(t.GetLayer(), (t.GetPosition().x / MM, t.GetPosition().y / MM), pcbmodel.shown(t))
              for t in texts(board) if t.GetLayer() in ids]
    out = []
    for s in shapes:
        where = "%s at (%.2f, %.2f)" % (board.GetLayerName(s.GetLayer()), s.GetStart().x / MM, s.GetStart().y / MM)
        poly = shape_poly(s)
        if poly is None:
            c202.fail("%s: open shape; a stiffener is a closed outline" % where)
            continue
        t = [m.group(1) for layer, pos, txt in labels for m in [THICK.search(txt)]
             if layer == s.GetLayer() and m and inside(pos, poly)]
        if not t:
            c202.fail("%s: no thickness text t=<mm> inside it" % where)
        out.append(poly)
    return out


def bends(board, c204):
    out = []
    for z in board.Zones():
        name = z.GetZoneName()
        if not z.GetIsRuleArea() or not name.upper().startswith("BEND"):
            continue
        m = BEND_NAME.match(name)
        if not m:
            c204.fail("rule area %r: name is not BEND<n>_R<mm>_A<deg>_<S|D>" % name)
            continue
        out.append({"name": name, "r": float(m.group(2)), "angle": float(m.group(3)), "type": m.group(4),
                    "poly": chain(z.Outline().Outline(0))})
    return out


def notes_text(board):
    """The text of every fabrication-notes item on User.Comments or User.Drawings (CRAFT-60)."""
    pn = pcbmodel.pcbnew
    got = [pcbmodel.shown(d) for d in board.GetDrawings() if d.GetClass() in ("PCB_TEXT", "PCB_TEXTBOX")
           and d.GetLayer() in (pn.Cmts_User, pn.Dwgs_User)]
    return "\n".join(t for t in got if re.search(r"fabrication notes|fab notes", t, re.I))


# --- the checks -------------------------------------------------------------------------------------------

def check(b, cfg, out, notes):
    """Append the flex results to `out`. `notes` is the board's fabrication-notes text (CRAFT-60)."""
    Check = pcbmodel.Check
    board = b.board
    process = cfg.get("process", "rigid")
    used = {k: n for k, n in role_items(board).items() if n}
    c200 = Check("CRAFT-200", "Q1", "Flex process declared in the craft configuration")
    if process not in RULES.limit("CRAFT-200", "processes"):
        c200.fail("process %r is not rigid, flex or rigid-flex" % process)
    if process == "rigid":
        if used or any(z.GetIsRuleArea() and z.GetZoneName().upper().startswith("BEND") for z in board.Zones()):
            c200.fail("process is rigid but the board draws on flex role layers (%s) or has BEND areas: set "
                      "process = \"flex\" in the craft configuration" % ", ".join(sorted(used)) or "BEND areas")
            out.append(c200)
        return
    c200.info.append("process = %s" % process)
    c201 = Check("CRAFT-201", "Q1", "Flex role layers named as the standard's table")
    for layer in sorted(used):
        got = board.GetLayerName(lid(board, layer))
        if got != ROLES[layer]:
            c201.fail("%s carries %d item(s) but is named %r, not %r" % (layer, used[layer], got, ROLES[layer]))
    c202 = Check("CRAFT-202", "Q1", "Stiffeners closed, with their thickness")
    stiff = stiffeners(board, c202)
    c203 = Check("CRAFT-203", "Q1", "Parts only on stiffened areas")
    edge = board_outline(board)
    for fp in board.GetFootprints():
        if not len(fp.Pads()) or "FPC-Tail_" in fp.GetFPIDAsString():
            continue
        layer = pcbmodel.pcbnew.F_CrtYd if not pcbmodel.is_on_bottom(fp) else pcbmodel.pcbnew.B_CrtYd
        lines = [support.drawn(pcbmodel.bbox_mm(g.GetBoundingBox()), g.GetWidth() / MM)
                 for g in fp.GraphicalItems() if g.GetLayer() == layer]
        if lines:
            box = (min(b[0] for b in lines), min(b[1] for b in lines), max(b[2] for b in lines),
                   max(b[3] for b in lines))
        else:
            box = pcbmodel.bbox_mm(fp.GetBoundingBox(False))
        if not support.supported(box, stiff, edge):
            c203.fail("%s: courtyard not inside a stiffener" % fp.GetReference())
    c204 = Check("CRAFT-204", "Q1", "Bend zones named with radius, angle and type; bend lines inside them")
    zones = bends(board, c204)
    lines = [((d.GetStart().x / MM, d.GetStart().y / MM), (d.GetEnd().x / MM, d.GetEnd().y / MM))
             for d in board.GetDrawings() if d.GetLayer() == lid(board, BEND_LINES) and d.GetClass() == "PCB_SHAPE"]
    for a, bb in lines:
        if not any(inside(a, z["poly"]) and inside(bb, z["poly"]) for z in zones):
            c204.fail("bend line (%.2f, %.2f)-(%.2f, %.2f) is not inside a BEND area" % (a + bb))
    out += [c200, c201, c202, c203, c204]
    out += bend_checks(board, cfg, zones, stiff, lines)
    out.append(ibeam_check(board, zones))
    out += coverlay_and_notes(board, cfg, notes)


def bend_checks(board, cfg, zones, stiff, lines):
    Check = pcbmodel.Check
    c205 = Check("CRAFT-205", "Q1", "Nothing that stiffens in a bend zone or its %.1f mm margin" % MARGIN)
    c206 = Check("CRAFT-206", "Q1", "Bend radius against the flex thickness")
    c207 = Check("CRAFT-207", "Q2", "Tracks cross bend lines at right angles")
    tol = RULES.limit("CRAFT-207", "crossing_tolerance_deg")
    thick = cfg.get("thickness_mm")
    layers = board.GetCopperLayerCount()
    for z in zones:
        poly, name = z["poly"], z["name"]
        for pad in board.GetPads():
            box = pcbmodel.bbox_mm(pad.GetBoundingBox())
            if poly_poly_dist(box_poly(box), poly) < MARGIN:
                c205.fail("%s: pad %s %s within %.1f mm" % (name, pad.GetParentFootprint().GetReference(),
                                                             pad.GetNumber(), MARGIN))
        widths = {}
        for t in board.GetTracks():
            a, bb = (t.GetStart().x / MM, t.GetStart().y / MM), (t.GetEnd().x / MM, t.GetEnd().y / MM)
            if t.GetClass() == "PCB_VIA":
                if seg_poly_dist(a, a, poly) < MARGIN + t.GetWidth(t.GetLayer()) / MM / 2:
                    c205.fail("%s: via at (%.2f, %.2f)" % ((name,) + a))
            elif seg_poly_dist(a, bb, poly) < MARGIN:
                widths.setdefault(t.GetNetname() or "(no net)", set()).add(round(t.GetWidth() / MM, 4))
        for net, w in sorted(widths.items()):
            if len(w) > 1:
                c205.fail("%s: net %s changes width (%s mm)" % (name, net, ", ".join("%g" % x for x in sorted(w))))
        for fp in board.GetFootprints():
            cy = fp.GetCourtyard(pcbmodel.pcbnew.B_CrtYd if pcbmodel.is_on_bottom(fp) else pcbmodel.pcbnew.F_CrtYd)
            if cy.OutlineCount() and poly_poly_dist(box_poly(pcbmodel.bbox_mm(cy.BBox())), poly) < MARGIN:
                c205.fail("%s: courtyard of %s" % (name, fp.GetReference()))
        for s in stiff:
            if poly_poly_dist(s, poly) < MARGIN:
                c205.fail("%s: a stiffener edge within %.1f mm" % (name, MARGIN))
        if thick is None:
            c206.fail("%s: no thickness_mm in the craft configuration" % name)
        else:
            ratio = (RULES.limit("CRAFT-206", "ratio_dynamic") if z["type"] == "D" else
                     RULES.limit("CRAFT-206", "ratio_one_layer" if layers == 1 else "ratio_multilayer"))
            if z["r"] < ratio * thick - 1e-9:
                c206.fail("%s: R %.3g mm < %g x %.3g mm = %.3g mm" % (name, z["r"], ratio, thick, ratio * thick))
            else:
                c206.info.append("%s: R %.3g mm >= %g x %.3g mm" % (name, z["r"], ratio, thick))
    for la, lb in lines:
        for t in board.GetTracks():
            if t.GetClass() == "PCB_VIA":
                continue
            a, bb = (t.GetStart().x / MM, t.GetStart().y / MM), (t.GetEnd().x / MM, t.GetEnd().y / MM)
            if seg_dist(a, bb, la, lb) > 0:
                continue
            ang = abs(math.degrees(math.atan2(bb[1] - a[1], bb[0] - a[0]) - math.atan2(lb[1] - la[1], lb[0] - la[0])))
            ang = ang % 180
            if abs(ang - 90) > tol:
                c207.fail("track (%.2f, %.2f)-(%.2f, %.2f) crosses a bend line at %.0f deg" % (a + bb + (ang,)))
    return [c205, c206, c207]


def ibeam_check(board, zones, step=0.05):
    """CRAFT-211: inside a bend zone, a track on one copper layer and a track on the next may overlap in plan
    view over no more than the wider track's width (a crossing); a longer overlap is a stacked pair."""
    c211 = pcbmodel.Check("CRAFT-211", "Q2", "No tracks stacked on adjacent layers through a bend")
    stack = list(board.GetEnabledLayers().CuStack())
    segs = {}
    for t in board.GetTracks():
        if t.GetClass() != "PCB_VIA" and t.GetLayer() in stack:
            segs.setdefault(t.GetLayer(), []).append(
                ((t.GetStart().x / MM, t.GetStart().y / MM), (t.GetEnd().x / MM, t.GetEnd().y / MM), t.GetWidth() / MM,
                 t.GetNetname()))
    for z in zones:
        for la, lb in zip(stack, stack[1:]):
            for a, b, wa, na in segs.get(la, []):
                n = max(1, int(math.hypot(b[0] - a[0], b[1] - a[1]) / step))
                pts = [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n + 1)]
                pts = [p for p in pts if inside(p, z["poly"])]
                for c, d, wc, nc in segs.get(lb, []):
                    hit = sum(1 for p in pts if pcbmodel.seg_point_dist(p[0], p[1], c[0], c[1], d[0], d[1]) < (wa + wc) / 2)
                    if hit * step > max(wa, wc) + step:
                        c211.fail("%s: %s on %s over %s on %s for %.2f mm" % (
                            z["name"], na or "(no net)", board.GetLayerName(la), nc or "(no net)",
                            board.GetLayerName(lb), hit * step))
    return c211


def coverlay_and_notes(board, cfg, notes):
    Check = pcbmodel.Check
    c208 = Check("CRAFT-208", "Q1", "Coverlay web and opening set in Board Setup from the fab's figures")
    ds = board.GetDesignSettings()
    bridge = cfg.get("coverlay_bridge_mm", RULES.limit("CRAFT-208", "coverlay_bridge_mm"))
    web = ds.m_SolderMaskMinWidth / MM
    if web + 1e-6 < bridge:
        c208.fail("minimum mask web %.4g mm < coverlay bridge %.4g mm" % (web, bridge))
    want = cfg.get("coverlay_expansion_mm")
    got = ds.m_SolderMaskExpansion / MM
    if want is None:
        c208.fail("no coverlay_expansion_mm in the craft configuration: the fab's coverlay opening, which it does not publish")
    elif abs(got - want) > 1e-6:
        c208.fail("mask expansion %.4g mm, the fab's coverlay expansion is %.4g mm" % (got, want))
    c212 = Check("CRAFT-212", "Q1", "Fabrication notes carry the flex items")
    missing = [t for t in RULES.limit("CRAFT-212", "notes_terms") if t not in notes.lower()]
    if missing:
        c212.fail("fabrication notes do not name: %s" % ", ".join(missing))
    return [c208, c212]
