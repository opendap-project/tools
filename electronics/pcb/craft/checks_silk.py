"""The silk, fabrication-layer and marking checks of the PCB craft check: references (CRAFT-10 to CRAFT-12),
pin 1 (CRAFT-13), power marks (CRAFT-14), silk to the board edge (CRAFT-08) and the board markings (CRAFT-20 to
CRAFT-24). pcb-craft-check.py binds its limits (bind) and gives it KiCad's module once a board is checked (use).
Python 3.9 (KiCad's)."""
import re

import pin1
from pcbmodel import (Check, _silk_points, bbox_mm, body_box, electrical, is_on_bottom, point_box_dist, prefix,
                      seg_point_dist, shown, silk_layers, to_mm)

pcbnew = None  # KiCad's module, set by use()
HOLDER = LICENCES = POLARISED = REF_NEAR = SILK_EDGE = None  # the check script's limits, set by bind()


def bind(names):
    """Take the check script's upper-case constants (its limits and sets)."""
    globals().update({k: v for k, v in names.items() if k.isupper()})


def use(module):
    """Take KiCad's pcbnew module once the check script has loaded it."""
    global pcbnew
    pcbnew = module


def check_refdes(b, out):
    c10 = Check("CRAFT-10", "Q2", "Every part has a visible reference designator on its side's silk")
    c11 = Check("CRAFT-11", "Q2", "Every part has ${REFERENCE} on its fabrication layer")
    c12 = Check("CRAFT-12", "Q3", "Reference designators one size per side, beside their part")
    sizes = {"top": {}, "bottom": {}}
    bodies = {fp.GetReference(): body_box(fp) for fp in b.fps}
    for fp in b.fps:
        if not electrical(fp):
            continue
        ref = fp.Reference()
        side_silk = pcbnew.B_SilkS if is_on_bottom(fp) else pcbnew.F_SilkS
        side_fab = pcbnew.B_Fab if is_on_bottom(fp) else pcbnew.F_Fab
        if not b.is_exempt(fp, "CRAFT-10", c10):
            if not ref.IsVisible() or ref.GetLayer() != side_silk:
                c10.fail(f"{fp.GetReference()}: reference hidden or not on its side's silk")
        if not b.is_exempt(fp, "CRAFT-11", c11):
            fab = [g for g in fp.GraphicalItems() if g.GetClass() == "PCB_TEXT"
                   and g.GetText() == "${REFERENCE}" and g.GetLayer() == side_fab]
            if not fab:
                c11.fail(f"{fp.GetReference()}: no ${{REFERENCE}} text on its fabrication layer")
        if ref.IsVisible() and ref.GetLayer() in silk_layers() and not b.is_exempt(fp, "CRAFT-12", c12):
            side = "bottom" if ref.GetLayer() == pcbnew.B_SilkS else "top"
            h = round(to_mm(ref.GetTextHeight()), 3)
            sizes[side].setdefault(h, []).append(fp.GetReference())
            pos = ref.GetPosition()
            x, y = to_mm(pos.x), to_mm(pos.y)
            own = point_box_dist(x, y, bodies[fp.GetReference()])
            if own > REF_NEAR:
                c12.fail(f"{fp.GetReference()}: reference {own:.2f} mm from its part (max {REF_NEAR} mm)")
            else:
                for other, box in bodies.items():
                    if other != fp.GetReference() and point_box_dist(x, y, box) < own - 1e-6:
                        c12.fail(f"{fp.GetReference()}: reference closer to {other} than to its own part")
                        break
    for side, hs in sizes.items():
        if len(hs) > 1:
            c12.fail(f"{side} reference designators in {len(hs)} sizes: "
                     + ", ".join(f"{h} mm ({len(r)})" for h, r in sorted(hs.items())))
    out += [c10, c11, c12]


def fab_body(fp):
    """The part's body for CRAFT-13: its fabrication outline's box, else its courtyard box."""
    layer = pcbnew.B_Fab if is_on_bottom(fp) else pcbnew.F_Fab
    boxes = [bbox_mm(g.GetBoundingBox()) for g in fp.GraphicalItems()
             if g.GetClass() == "PCB_SHAPE" and g.GetLayer() == layer]
    if not boxes:
        return body_box(fp)
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def check_pin1(b, out):
    c = Check("CRAFT-13", "Q1", "Pin-1 and polarity marks on polarised parts")
    for fp in b.fps:
        if prefix(fp) not in POLARISED or not electrical(fp) or b.is_exempt(fp, c.id, c):
            continue
        pads = [p for p in fp.Pads() if p.GetNumber()]
        first = [p for p in pads if p.GetNumber() in ("1", "A1")]
        if not first or len(pads) < 2:
            continue
        body = fab_body(fp)
        lands = [(p.GetNumber(), bbox_mm(p.GetBoundingBox())) for p in pads]
        marked = False
        for s, owner in b.shapes:
            if owner is not fp:
                continue
            box = bbox_mm(s.GetBoundingBox())
            centre = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
            if pin1.next_to_pin1(centre, body, lands, first[0].GetNumber()):
                marked = True
                break
        if not marked:
            c.fail(f"{fp.GetReference()}: no silk mark next to pin {first[0].GetNumber()}")
    out.append(c)


def check_power_marks(b, out):
    c = Check("CRAFT-14", "Q1", "Battery and power-input connectors marked + and −")
    texts = [(t, o) for t, o in b.silk_texts()]
    for fp in b.fps:
        role = fp.GetFieldText("Craft_Role") if fp.HasField("Craft_Role") else ""
        if not (prefix(fp) == "BT" or re.search(r"battery|power-input", role)):
            continue
        if b.is_exempt(fp, c.id, c):
            continue
        box = body_box(fp)
        near = [shown(t).strip() for t, _ in texts
                if point_box_dist(to_mm(t.GetPosition().x), to_mm(t.GetPosition().y), box) <= 3.0]
        if "+" not in near:
            c.fail(f"{fp.GetReference()}: no '+' silk mark within 3 mm")
    out.append(c)


def check_silk_edge(b, out):
    c = Check("CRAFT-08", "Q2", f"Silk {SILK_EDGE} mm from the board edge")
    segs = b.outline_segments()
    if not segs:
        c.fail("no board outline on Edge.Cuts")
        out.append(c)
        return
    poly = pcbnew.SHAPE_POLY_SET()
    try:
        have_poly = b.board.GetBoardPolygonOutlines(poly, True)
    except TypeError:
        have_poly = b.board.GetBoardPolygonOutlines(poly)
    items = [(t, o) for t, o in b.silk_texts()] + list(b.shapes)
    for item, owner in items:
        pts, half = _silk_points(item)
        worst = min(min(seg_point_dist(px, py, a[0], a[1], e[0], e[1]) for a, e in segs)
                    for px, py in pts) - half
        inside = True
        if have_poly:
            inside = all(poly.Contains(pcbnew.VECTOR2I(pcbnew.FromMM(px), pcbnew.FromMM(py)))
                         for px, py in pts)
        if worst < SILK_EDGE - 1e-6 or not inside:
            what = shown(item) if item.GetClass() in ("PCB_TEXT", "PCB_FIELD") else item.GetShapeStr()
            who = f"{owner.GetReference()} " if owner else ""
            c.fail(f"{who}{what!r} on {item.GetLayerName()}: "
                   + (f"{worst:.2f} mm from the edge" if inside else "outside the board"))
    out.append(c)


def check_markings(b, cfg, out):
    tb = b.board.GetTitleBlock()
    title, rev, date, company = tb.GetTitle(), tb.GetRevision(), tb.GetDate(), tb.GetCompany()
    silk = " | ".join(shown(t) for t, o in b.silk_texts() if o is None)
    c20 = Check("CRAFT-20", "Q1", "Board name and revision on the silk")
    if not title or title not in silk:
        c20.fail("board name (title block title) not on the silk" if title else "title block has no title")
    if not rev or not re.search(re.escape(rev), silk):
        c20.fail("revision (title block revision) not on the silk" if rev else "title block has no revision")
    c21 = Check("CRAFT-21", "Q2", "Date, copyright holder and licence on the silk")
    if not date or date not in silk:
        c21.fail("issue date (title block date) not on the silk")
    if HOLDER not in silk:
        c21.fail(f"'{HOLDER}' not on the silk")
    if not any(lic in silk for lic in LICENCES):
        c21.fail("licence (CERN-OHL-S-2.0 or CERN-OHL-W-2.0) not on the silk")
    c22 = Check("CRAFT-22", "Q3", "Source location and the OpenDAP mark on the board")
    if not re.search(r"github\.com/opendap-project/[\w.-]+", silk):
        c22.fail("source location (github.com/opendap-project/<repository>) not on the silk")
    marks = [fp for fp in b.fps if re.match(r"OpenDAP_(Mark|Logo|Wordmark)", str(fp.GetFPID().GetLibItemName()))]
    if not marks:
        c22.fail("no OpenDAP mark footprint (OpenDAP_Mark*, OpenDAP_Logo*, OpenDAP_Wordmark*)")
    c23 = Check("CRAFT-23", "Q1", "OSHW mark only with an OSHWA certification UID")
    oshw_fp = [fp.GetReference() for fp in b.fps if "OSHW" in str(fp.GetFPID().GetLibItemName()).upper()]
    oshw_txt = "OSHW" in silk.upper()
    uid = cfg.get("oshwa_uid", "")
    if (oshw_fp or oshw_txt):
        if not re.fullmatch(r"[A-Z]{2}\d{1,6}", uid or ""):
            c23.fail("OSHW mark on the board but no OSHWA UID in the configuration (oshwa_uid)")
        elif uid not in silk:
            c23.fail(f"OSHWA UID {uid} not on the silk next to the mark")
    else:
        c23.info.append("no OSHW mark")
    c24 = Check("CRAFT-24", "Q2", "Title block complete")
    if not title:
        c24.fail("no title")
    if not rev:
        c24.fail("no revision")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date or ""):
        c24.fail(f"date {date!r} is not ISO 8601 (YYYY-MM-DD)")
    if company != HOLDER:
        c24.fail(f"company {company!r} is not '{HOLDER}'")
    out += [c20, c21, c22, c23, c24]
