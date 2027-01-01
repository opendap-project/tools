"""The footprint writer of kigen.py: pads in the anchor frame, silk, fabrication outline, courtyard and the
pin-1 mark to the craft standard (see kigen.py's docstring for the conventions)."""

from __future__ import annotations

import math

import custom_pads
from craftlimits import limit, text_size
from kisexpr import GENERATOR, S, Sym, dump, font, line, num, poly, rect

FP_VERSION = "20260206"
MODEL_PATH = "${OPENDAP_KICAD_3DMODELS}/%s.3dshapes/%s.step"
SILK_W = limit("CRAFT-05", "silk_stroke_mm")
SILK_PAD_CLR = limit("CRAFT-07", "silk_to_pad_mm")
SILK_BODY_OFFSET = 0.1  # silk outline outside the fab outline
SILK_EDGE_CLR = limit("CRAFT-08", "silk_to_edge_mm")  # silk to the board edge, kept from the mating face of an edge part
SIDES = {"top": 0, "right": 1, "bottom": 2, "left": 3}  # silk outline segments, corners TL TR BR BL
FAB_W = 0.10           # KLC F5.2
CRT_W = 0.05           # KLC F5.3
CRT_CLASS = {"small": 0.15, "default": 0.25, "connector": 0.5, "bga": 1.0}  # KLC F5.3
TRI_BASE, TRI_H = 0.6, 0.45  # pin-1 triangle
REF_SIZE, REF_W = text_size(1.0)  # CRAFT-02: the reference designators' size


def expand_pads(fp):
    """Every pad of the footprint in the data frame: dicts with number, at, size, shape, type…"""
    pads = []
    for p in fp.get("pads", []):
        pads.append(dict(p))
    for r in fp.get("rows", []):
        for i in range(r["count"]):
            d = {k: v for k, v in r.items() if k not in ("first", "count", "step", "start", "pitch")}
            d["number"] = str(r["first"] + i * r.get("step", 1))
            d["at"] = [r["start"][0] + i * r["pitch"][0], r["start"][1] + i * r["pitch"][1]]
            pads.append(d)
    for v in fp.get("vias", []):
        for ix in range(v["count"][0]):
            for iy in range(v["count"][1]):
                pads.append({"number": v["number"], "type": "via", "shape": "circle",
                             "at": [v["start"][0] + ix * v["pitch"][0], v["start"][1] + iy * v["pitch"][1]],
                             "size": [v["diameter"], v["diameter"]], "drill": v["drill"]})
    for a in fp.get("paste", []):
        for ix in range(a["count"][0]):
            for iy in range(a["count"][1]):
                pads.append({"number": "", "type": "paste", "shape": a.get("shape", "roundrect"),
                             "rratio": a.get("rratio", 0.25),
                             "at": [a["start"][0] + ix * a["pitch"][0], a["start"][1] + iy * a["pitch"][1]],
                             "size": list(a["size"])})
    pads += custom_pads.ring_pads(fp) + custom_pads.sector_pads(fp) + custom_pads.poly_pads(fp)
    for p in pads:
        p.setdefault("type", "smd")
        p.setdefault("shape", "roundrect" if p["type"] == "smd" else "circle")
        p["number"] = str(p["number"])
        # `side = "back"`: an SMD pad on the back copper (an edge-mount connector straddling the board)
        if "side" in p:
            if p["side"] not in ("front", "back"):
                raise ValueError("pad %s: side %r is not front or back" % (p["number"], p["side"]))
            if p["type"] != "smd":
                raise ValueError("pad %s: only an SMD pad takes a side" % p["number"])
    return pads


def anchor(fp, pads):
    """Translation that puts the anchor at (0, 0): body centroid (SMD) or pin 1 (THT only)."""
    if fp.get("attr", "smd") == "through_hole" and not any(p["type"] == "smd" for p in pads):
        p1 = [p for p in pads if p["number"] == "1"][0]
        return -p1["at"][0], -p1["at"][1]
    off = fp.get("body_offset", [0.0, 0.0])
    return -off[0], -off[1]


def frame(part):
    """The footprint in the anchor frame: pads, body rect, extra fab outline, model boxes."""
    fp = part["footprint"]
    pads = expand_pads(fp)
    dx, dy = anchor(fp, pads)
    for p in pads:
        p["at"] = [round(p["at"][0] + dx, 6), round(p["at"][1] + dy, 6)]
    b = fp["body"]
    off = fp.get("body_offset", [0.0, 0.0])
    cx, cy = off[0] + dx, off[1] + dy
    body = (cx - b["x"] / 2, cy - b["y"] / 2, cx + b["x"] / 2, cy + b["y"] / 2)
    outline = [[x + dx, y + dy] for x, y in fp.get("fab_outline", [])]
    boxes = []
    for m in (fp["model"] if isinstance(fp.get("model"), list) else []):
        boxes.append({"size": m["size"], "at": [m["at"][0] + dx, m["at"][1] + dy, m["at"][2]]})
    if not boxes:
        boxes = [{"size": [b["x"], b["y"], b["z"] - b.get("standoff", 0.0)],
                  "at": [cx, cy, b.get("standoff", 0.0)]}]
    mark = fp.get("pin1_mark")
    if mark:
        mark = {"at": [mark["at"][0] + dx, mark["at"][1] + dy], "direction": mark["direction"]}
    return pads, body, outline, boxes, mark


def pad_box(p, grow=0.0):
    if p.get("extent"):  # a custom pad: its primitives' box, relative to the pad position
        e, (x, y) = p["extent"], p["at"]
        return (x + e[0] - grow, y + e[1] - grow, x + e[2] + grow, y + e[3] + grow)
    w, h = p["size"]
    if p["type"] in ("thru_hole", "np_thru_hole", "via") and p.get("drill"):
        d = p["drill"]
        dw, dh = (d, d) if not isinstance(d, list) else d
        w, h = max(w, dw), max(h, dh)
    x, y = p["at"]
    return (x - w / 2 - grow, y - h / 2 - grow, x + w / 2 + grow, y + h / 2 + grow)


def copper(pads):
    """Pads that keep silk and courtyard away: every pad but paste-only apertures (a mask aperture
    of a solder-mask-defined land counts, as its opening exposes metal)."""
    return [p for p in pads if p["type"] != "paste"]


def union(boxes):
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def clip_segment(a, b, keepouts):
    """Split the axis-aligned segment a-b by removing the parts inside the keepout boxes."""
    horiz = abs(a[1] - b[1]) < 1e-9
    if horiz:
        lo, hi, c = min(a[0], b[0]), max(a[0], b[0]), a[1]
    else:
        lo, hi, c = min(a[1], b[1]), max(a[1], b[1]), a[0]
    cuts = []
    for k in keepouts:
        if horiz and k[1] < c < k[3]:
            cuts.append((k[0], k[2]))
        elif not horiz and k[0] < c < k[2]:
            cuts.append((k[1], k[3]))
    spans = [(lo, hi)]
    for c0, c1 in cuts:
        nxt = []
        for s0, s1 in spans:
            if c1 <= s0 or c0 >= s1:
                nxt.append((s0, s1))
                continue
            if c0 > s0:
                nxt.append((s0, c0))
            if c1 < s1:
                nxt.append((c1, s1))
        spans = nxt
    out = []
    for s0, s1 in spans:
        if s1 - s0 < 0.2:  # stubs shorter than 0.2 mm read as dirt, drop them
            continue
        out.append(((s0, c), (s1, c)) if horiz else ((c, s0), (c, s1)))
    return out


def grid_out(v, g=0.01, up=True):
    f = math.ceil if up else math.floor
    return round(f(round(v / g, 6)) * g, 2)


def triangle(at, direction):
    x, y = at
    h, b = TRI_H, TRI_BASE / 2
    # the tip is at `at`, the base behind it
    if direction == "right":
        return [[x, y], [x - h, y - b], [x - h, y + b]]
    if direction == "left":
        return [[x, y], [x + h, y - b], [x + h, y + b]]
    if direction == "down":
        return [[x, y], [x - b, y - h], [x + b, y - h]]
    return [[x, y], [x - b, y + h], [x + b, y + h]]  # up


def tri_box(pts):
    return (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))


def overlaps(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def pin1_number(part):
    """Pad that carries the pin-1 mark: [footprint] pin1, else "1", else the first listed pin."""
    fp = part["footprint"]
    if fp.get("pin1"):
        return fp["pin1"]
    nums = [str(p["number"]) for p in part["pins"]]
    return "1" if "1" in nums or not nums else nums[0]


def pin1_triangle(pads, body, first="1", crt=None):
    """The pin-1 mark (CRAFT-13): a triangle outside the body and clear of every pad, next to pin 1. Of the
    places that qualify, the one that grows the courtyard `crt` least, since the courtyard covers the mark;
    without `crt`, the first (nearest body side). A part with one land has nothing to tell apart: no mark."""
    if len({p["number"] for p in copper(pads) if p["number"]}) < 2:
        return None
    p1s = [p for p in copper(pads) if p["number"] == first]
    if not p1s:
        return None
    p1 = p1s[0]
    pb = pad_box(p1)
    gap = SILK_PAD_CLR + 0.05
    keep = [pad_box(p, SILK_PAD_CLR) for p in copper(pads)]
    sb = (body[0] - SILK_BODY_OFFSET - SILK_W, body[1] - SILK_BODY_OFFSET - SILK_W,
          body[2] + SILK_BODY_OFFSET + SILK_W, body[3] + SILK_BODY_OFFSET + SILK_W)
    x, y = p1["at"]
    # outward from pad 1, nearest body side first; the tip outside both the pad and the body
    sides = sorted([("left", x - body[0]), ("right", body[2] - x), ("top", y - body[1]), ("bottom", body[3] - y)],
                   key=lambda t: t[1])
    cands = []
    for side, _ in sides:
        if side == "left":
            cands.append(([min(pb[0] - gap, sb[0] - 0.05), y], "right"))
        elif side == "right":
            cands.append(([max(pb[2] + gap, sb[2] + 0.05), y], "left"))
        elif side == "top":
            cands.append(([x, min(pb[1] - gap, sb[1] - 0.05)], "down"))
        else:
            cands.append(([x, max(pb[3] + gap, sb[3] + 0.05)], "up"))
    cands.append(([sb[0] - 0.05, sb[1] - 0.05], "right"))
    ok = []
    for at, d in cands:
        pts = triangle(at, d)
        tb = tri_box(pts)
        if overlaps(tb, (body[0], body[1], body[2], body[3])):
            continue
        if any(overlaps(tb, k) for k in keep):
            continue
        if crt is None:
            return pts
        if marks_pin1(((tb[0] + tb[2]) / 2, (tb[1] + tb[3]) / 2), p1, pads):
            ok.append(pts)
    if not ok:  # none is next to pin 1 by the land-edge rule: the nearest body side, as before
        return pin1_triangle(pads, body, first)
    area = lambda b: (b[2] - b[0]) * (b[3] - b[1])  # noqa: E731
    return min(ok, key=lambda pts: round(area(cover(crt, tri_box(pts))) - area(crt), 6))  # first on a tie


def pin1_exemption(pads, first, tri):
    """The Craft_Exempt text when the mark `tri` cannot be next to pin 1 by CRAFT-13's rule, else "".

    A land enclosed by other lands (a microphone's signal pads inside its ground ring) has no point outside the
    body nearer to it than to the lands around it: the placer then takes the nearest body side, which shows pin
    1's side and corner, and the footprint says why the rule is not met."""
    p1 = [p for p in copper(pads) if p["number"] == first][0]
    tb = tri_box(tri)
    centre = ((tb[0] + tb[2]) / 2, (tb[1] + tb[3]) / 2)
    if marks_pin1(centre, p1, pads):
        return ""
    def gap(b):
        return math.hypot(max(b[0] - centre[0], 0, centre[0] - b[2]), max(b[1] - centre[1], 0, centre[1] - b[3]))
    own = gap(pad_box(p1))
    nearer = sorted({p["number"] for p in copper(pads) if p["number"] and p["number"] != first
                     and gap(pad_box(p)) <= own + 1e-6})
    return ("CRAFT-13: pin %s's land is enclosed by pads %s, so no point outside the body is nearer to it; "
            "the triangle marks pin %s's side" % (first, ", ".join(nearer), first))


def marks_pin1(centre, p1, pads):
    """CRAFT-13 "next to pin 1": the centre is nearer to the edge of pin 1's land than to the edge of any
    other land (pads drawn on one land are one land), as the craft standard states it."""
    def gap(b):
        return math.hypot(max(b[0] - centre[0], 0, centre[0] - b[2]), max(b[1] - centre[1], 0, centre[1] - b[3]))
    own = gap(pad_box(p1))
    lands = {tuple(round(v, 4) for v in pad_box(p)) for p in copper(pads) if p["number"] and p["number"] != p1["number"]}
    return all(own < gap(b) - 1e-6 for b in lands if b != tuple(round(v, 4) for v in pad_box(p1)))


def cover(crt, tb):
    """The courtyard `crt` grown, on the 0.01 mm grid, to cover the box `tb`."""
    return (min(crt[0], grid_out(tb[0], up=False)), min(crt[1], grid_out(tb[1], up=False)),
            max(crt[2], grid_out(tb[2])), max(crt[3], grid_out(tb[3])))


def pad_node(p):
    t = p["type"]
    kind = {"smd": "smd", "paste": "smd", "copper": "smd", "aperture": "smd", "thru_hole": "thru_hole",
            "via": "thru_hole", "np_thru_hole": "np_thru_hole"}[t]
    shape = p["shape"]
    node = S("pad", p["number"], Sym(kind), Sym(shape), S("at", num(p["at"][0]), num(p["at"][1])),
             S("size", num(p["size"][0]), num(p["size"][1])))
    if t in ("thru_hole", "np_thru_hole", "via"):
        d = p["drill"]
        if isinstance(d, list):
            node.append(S("drill", Sym("oval"), num(d[0]), num(d[1])))
        else:
            node.append(S("drill", num(d)))
    if t == "via":
        node.append(S("property", Sym("pad_prop_heatsink")))
    if t == "smd":
        f = "B" if p.get("side") == "back" else "F"
        layers = [f + ".Cu", f + ".Mask"] + ([f + ".Paste"] if p.get("paste", True) else [])
    elif t == "paste":
        layers = ["F.Paste"]
    elif t == "copper":  # the copper of a solder-mask-defined land: covered by the mask
        layers = ["F.Cu"]
    elif t == "aperture":  # its exposed metal: mask opening and paste, no copper
        layers = ["F.Mask", "F.Paste"]
    elif t == "via":
        layers = ["*.Cu"]
    else:
        layers = ["*.Cu", "*.Mask"]
    node.append(S("layers", *layers))
    if t == "via" or t == "thru_hole":
        node.append(S("remove_unused_layers", Sym("no")))
    if shape == "roundrect":
        node.append(S("roundrect_rratio", num(p.get("rratio", 0.25))))
    if p.get("mask_margin"):
        node.append(S("solder_mask_margin", num(p["mask_margin"])))
    elif t == "aperture":  # the opening is the drawn exposed metal: no board-default expansion
        node.append(S("solder_mask_margin", 0))
    if shape == "custom":
        node += custom_pads.primitives(p, S, Sym, num)
    return node


def _silk(n, fp, body, base, pads, tri):
    """The silk of a footprint (CRAFT-05, -07, -08, -13), appended to its node `n`; `base` is the courtyard before
    the pin-1 mark grows it."""
    # silk: body outline outside the fab outline, clipped clear of every pad (CRAFT-07)
    # An edge connector's mating face (`mating_side`, data frame) stands at the board edge: no silk
    # on it, and the outline stops SILK_EDGE_CLR inside the face, so the silk keeps CRAFT-08's
    # 0.5 mm from an edge the face reaches. A body that overhangs the edge names the edge instead
    # (`board_edge`), and the outline stops SILK_EDGE_CLR inside it.
    o = SILK_BODY_OFFSET + SILK_W / 2
    sb = [body[0] - o, body[1] - o, body[2] + o, body[3] + o]
    mating = fp.get("mating_side")
    if "board_edge" in fp and not mating:
        raise ValueError("%s: board_edge needs a mating_side" % fp.get("name", "footprint"))
    if mating:
        k = {"left": 0, "top": 1, "right": 2, "bottom": 3}[mating]   # index in the (x0, y0, x1, y1) box
        face = body[k]
        if "board_edge" in fp:
            # a body that overhangs the board (an edge-mount SMA): the board edge runs at `board_edge` on the
            # mating axis, in the data frame; the anchor frame is the data frame moved by the body's centre
            # less its offset, so the silk stays on the board, CRAFT-08's distance inside that edge
            off = fp.get("body_offset", [0.0, 0.0])
            axis = k % 2
            face = fp["board_edge"] + (body[axis] + body[axis + 2]) / 2 - off[axis]
        sb[k] = face + (SILK_EDGE_CLR + SILK_W / 2) * (1 if k in (0, 1) else -1)
    # the outline stays inside the courtyard (KLC F5.3 bounds the part with it): on a small-class
    # part (0.15 mm) whose body passes its pads, the outline moves in and the pads then clip it
    h = SILK_W / 2
    sb = [max(sb[0], base[0] + h), max(sb[1], base[1] + h), min(sb[2], base[2] - h), min(sb[3], base[3] - h)]
    corners = [(sb[0], sb[1]), (sb[2], sb[1]), (sb[2], sb[3]), (sb[0], sb[3])]
    # paste-only apertures keep silk away too: KiCad measures silk clearance to every pad
    keep = [pad_box(p, SILK_PAD_CLR + SILK_W / 2) for p in pads]
    for i in range(4 if fp.get("silk_outline", True) else 0):  # silk_outline = false: a land meant to stand
        if mating and i == SIDES[mating]:                        # against a board edge (lands.py)
            continue
        for a, b in clip_segment(corners[i], corners[(i + 1) % 4], keep):
            n.append(line(a, b, "F.SilkS", SILK_W))
    if tri:
        n.append(poly(tri, "F.SilkS", 0, True))


def chamfer_corner(body, at):
    """The body corner that carries the fab outline's pin-1 chamfer (KLC F5.2): the one on pin 1's side of the
    body centre, pin 1's centre being `at`. A pin 1 in the middle of a side takes the top end of a left or right
    side and the left end of a top or bottom side; no pin 1 (`at` None), the top-left corner."""
    if at is None:
        return (body[0], body[1])
    eps = 1e-4
    cx, cy = (body[0] + body[2]) / 2, (body[1] + body[3]) / 2
    x = body[2] if at[0] - cx > eps else body[0]
    y = body[3] if at[1] - cy > eps else body[1]
    return (x, y)


def chamfered(body, corner):
    """The body outline with a chamfer at `corner`, from the top-left corner clockwise (y down); a top-left
    chamfer keeps the outline KiCad's generator has always written."""
    c = min(1.0, 0.25 * min(body[2] - body[0], body[3] - body[1]))
    x0, y0, x1, y1 = body
    cut = {  # each corner, cut: the point on the edge that arrives at it, then the one on the edge that leaves it
        (x0, y0): None,
        (x1, y0): [[x1 - c, y0], [x1, y0 + c]],
        (x1, y1): [[x1, y1 - c], [x1 - c, y1]],
        (x0, y1): [[x0 + c, y1], [x0, y1 - c]],
    }
    corner = tuple(corner)
    if corner == (x0, y0):
        return [[x0 + c, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0 + c]]
    pts = []
    for k in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
        pts += cut[k] if k == corner else [list(k)]
    return pts


def _fab(n, body, outline, crt, at=None):
    """The fab outline and ${REFERENCE} (KLC F5.2) and the courtyard `crt` (KLC F5.3), appended to the node `n`;
    `at` is pin 1's centre, which places the chamfer."""
    # fab: body with a pin-1 chamfer (KLC F5.2) unless an explicit outline is given
    if outline:
        n.append(poly(outline, "F.Fab", FAB_W, False))
    else:
        n.append(poly(chamfered(body, chamfer_corner(body, at)), "F.Fab", FAB_W, False))
    n.append(rect(crt, "F.CrtYd", CRT_W))
    fsize = max(0.5, min(1.0, round(0.25 * min(body[2] - body[0], body[3] - body[1]), 2)))
    n.append(S("fp_text", Sym("user"), "${REFERENCE}",
               S("at", num((body[0] + body[2]) / 2), num((body[1] + body[3]) / 2), 0),
               S("layer", "F.Fab"), font(fsize, round(fsize * 0.15, 3))))


def footprint(part):
    fp = part["footprint"]
    lib = part["part"]["library"]
    pads, body, outline, boxes, mark = frame(part)
    cu = copper(pads)
    crt_clr = CRT_CLASS[fp.get("courtyard_class", "default")]
    allb = union([pad_box(p) for p in cu] + [body])
    crt = (grid_out(allb[0] - crt_clr, up=False), grid_out(allb[1] - crt_clr, up=False),
           grid_out(allb[2] + crt_clr), grid_out(allb[3] + crt_clr))
    base = crt
    tri = pin1_triangle(pads, body, pin1_number(part), crt) if not mark else triangle(mark["at"], mark["direction"])
    if fp.get("polarised") is False:  # a land of a non-polarised part (lands.py): no pin-1 mark (CRAFT-13)
        tri = None
    if tri:  # the courtyard covers the pin-1 mark too, so a neighbour's silk never meets it (CRAFT-13)
        crt = cover(crt, tri_box(tri))

    n = S("footprint", fp["name"], S("version", Sym(FP_VERSION)), S("generator", GENERATOR),
          S("layer", "F.Cu"), S("descr", fp.get("description", "")), S("tags", fp.get("tags", "")))
    prop = lambda k, v, at, layer, hide=False: S(
        "property", k, v, S("at", num(at[0]), num(at[1]), 0), S("layer", layer),
        *([S("hide", Sym("yes"))] if hide else []), font(1.0, 0.15))
    top = min([crt[1]] + ([pt[1] for pt in tri] if tri else []))
    bot = max([crt[3]] + ([pt[1] for pt in tri] if tri else []))
    n.append(prop("Reference", "REF**", (0, round(top - 0.7, 2)), "F.SilkS"))
    n.append(prop("Value", fp["name"], (0, round(bot + 0.7, 2)), "F.Fab"))
    # a land shared by several parts names the document of its drawing (footprint.datasheet), so
    # the footprint file is the same whichever part writes it
    n.append(prop("Datasheet", fp.get("datasheet", part["part"].get("datasheet", "")), (0, 0), "F.Fab", True))
    n.append(prop("Description", fp.get("description", ""), (0, 0), "F.Fab", True))
    why = pin1_exemption(pads, pin1_number(part), tri) if tri and not mark else ""
    if why:  # the board craft check reads the field (Craft_Exempt, pcb-craft-check)
        n.append(prop("Craft_Exempt", why, (0, 0), "F.Fab", True))
    n.append(S("attr", Sym(fp.get("attr", "smd"))))
    n.append(S("duplicate_pad_numbers_are_jumpers", Sym("no")))

    _silk(n, fp, body, base, pads, tri)
    p1 = [p for p in copper(pads) if p["number"] == pin1_number(part)]
    _fab(n, body, outline, crt, p1[0]["at"] if p1 and fp.get("polarised") is not False else None)

    def key(p):
        order = {"paste": 0, "via": 2}.get(p["type"], 1)
        nm = p["number"]
        return (order, (0, int(nm)) if nm.isdigit() else (1, nm), p["at"][0], p["at"][1])
    for p in sorted(pads, key=key):
        n.append(pad_node(p))
    n.append(S("embedded_fonts", Sym("no")))
    if fp.get("model", True):  # a land may use an envelopes.toml model (`envelope`) or have none (lands.py)
        n.append(S("model", MODEL_PATH % (lib, fp.get("envelope", fp["name"])), S("offset", S("xyz", 0, 0, 0)),
                   S("scale", S("xyz", 1, 1, 1)), S("rotate", S("xyz", 0, 0, 0))))
    model = {"name": fp["name"], "library": lib, "boxes": boxes,
             "source": "envelope from %s" % fp["body"].get("cite", "")}
    return dump(n) + "\n", model
