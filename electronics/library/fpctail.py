#!/usr/bin/env python3
"""Generate the FPC-tail footprints: the contact fingers, outline, coverlay opening, stiffener and
back-copper keep-out of a flex tail that mates a connector, from the connector catalogue.

Usage:
    fpctail.py [--check] [--out DIR] [TAIL.toml ...]

Each tail is one TOML file under generator/tails/<key>/ (schema in generator/README.md, "FPC tails").
Every dimension cites the catalogue page it was transcribed from. The output goes to
footprints/fpc-tail.pretty/<name>.kicad_mod. With --check nothing is written; the exit status is 1
if a generated file differs from the committed one.

The layers follow the flex layer roles of the craft standard (RFC 0023 §1): the tail outline on
Edge.Cuts (an open path: the flex outline continues from its two ends), the coverlay opening on
F.Mask, the stiffener as a closed shape on its stiffener user layer with the text
"<material> t=${Stiffener_t}" (the board sets the footprint field Stiffener_t), and the area where
the catalogue forbids back copper as a B.Cu keep-out rule area named TAIL-NO-BACK-COPPER. Contact 1 gets
a triangle on F.SilkS past the tail's end (CRAFT-13); where no mark there can be next to it by the rule
(staggered rows, or contact 1 too near the side), the footprint carries a Craft_Exempt field saying why.
Coordinates: millimetres, top view of the contact face, +y down, origin at the centre of the tip,
the tail running toward +y.
"""

import glob
import os
import sys
import tomllib

import libconfig  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pcb", "craft"))
import pin1  # noqa: E402  CRAFT-13's geometry, shared with odw craft

ROOT = libconfig.out()
TAILS = libconfig.data("tails")
OUT = libconfig.out("footprints", "fpc-tail.pretty")
LIBRARY = "fpc-tail"
# Stiffener user layers by material and side (craft standard, flex layer roles).
STIFFENER_LAYERS = {("PI", "F"): "User.11", ("PI", "B"): "User.12", ("FR4", "F"): "User.13",
                    ("FR4", "B"): "User.14", ("Steel", "F"): "User.15", ("Steel", "B"): "User.16"}


def num(v):
    s = ("%.4f" % v).rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def stroke(width):
    return "\t\t(stroke\n\t\t\t(width %s)\n\t\t\t(type solid)\n\t\t)\n" % num(width)


def line(a, b, layer, width):
    return ("\t(fp_line\n\t\t(start %s %s)\n\t\t(end %s %s)\n" % (num(a[0]), num(a[1]), num(b[0]), num(b[1]))
            + stroke(width) + "\t\t(layer \"%s\")\n\t)\n" % layer)


def arc(a, m, b, layer, width):
    return ("\t(fp_arc\n\t\t(start %s %s)\n\t\t(mid %s %s)\n\t\t(end %s %s)\n"
            % (num(a[0]), num(a[1]), num(m[0]), num(m[1]), num(b[0]), num(b[1]))
            + stroke(width) + "\t\t(layer \"%s\")\n\t)\n" % layer)


def rect(a, b, layer, width, fill=False):
    return ("\t(fp_rect\n\t\t(start %s %s)\n\t\t(end %s %s)\n" % (num(a[0]), num(a[1]), num(b[0]), num(b[1]))
            + stroke(width) + "\t\t(fill %s)\n\t\t(layer \"%s\")\n\t)\n" % ("yes" if fill else "no", layer))


def text(kind, value, at, layer, size=1.0, thick=0.15, hide=False):
    head = "\t(property \"%s\" \"%s\"" % (kind, value) if kind else "\t(fp_text user \"%s\"" % value
    return (head + "\n\t\t(at %s %s 0)\n\t\t(layer \"%s\")\n" % (num(at[0]), num(at[1]), layer)
            + ("\t\t(hide yes)\n" if hide else "")
            + "\t\t(effects\n\t\t\t(font\n\t\t\t\t(size %s %s)\n\t\t\t\t(thickness %s)\n\t\t\t)\n\t\t)\n\t)\n"
            % (num(size), num(size), num(thick)))


def pads(tail):
    """Every finger: (number, x, y, w, h), from the rows."""
    out = []
    for r in tail["rows"]:
        for i in range(r["count"]):
            n = r["first"] + i * r.get("step", 1)
            x = r["start"][0] + i * r["pitch"]
            out.append((str(n), x, r["start"][1], r["size"][0], r["size"][1]))
    return out


def outline(t):
    """The tail's Edge.Cuts path: up one side, across the tip with its corner radii, down the other."""
    w, r, L = t["width"] / 2, t["corner_radius"], t["length"]
    k = r * (1 - 0.5 ** 0.5)
    if r == 0:
        return (line((-w, L), (-w, 0), "Edge.Cuts", 0.05) + line((-w, 0), (w, 0), "Edge.Cuts", 0.05)
                + line((w, 0), (w, L), "Edge.Cuts", 0.05))
    return (line((-w, L), (-w, r), "Edge.Cuts", 0.05)
            + arc((-w, r), (-w + k, k), (-w + r, 0), "Edge.Cuts", 0.05)
            + line((-w + r, 0), (w - r, 0), "Edge.Cuts", 0.05)
            + arc((w - r, 0), (w - k, k), (w, r), "Edge.Cuts", 0.05)
            + line((w, r), (w, L), "Edge.Cuts", 0.05))


def keepout(t):
    w, L = t["width"] / 2, t["back_copper_keepout"]
    pts = "".join("\t\t\t\t(xy %s %s)\n" % (num(x), num(y)) for x, y in ((-w, 0), (w, 0), (w, L), (-w, L)))
    return ("\t(zone\n\t\t(net 0)\n\t\t(net_name \"\")\n\t\t(layer \"B.Cu\")\n\t\t(uuid \"%s\")\n"
            "\t\t(name \"TAIL-NO-BACK-COPPER\")\n\t\t(hatch edge 0.5)\n\t\t(connect_pads\n\t\t\t(clearance 0)\n\t\t)\n"
            "\t\t(min_thickness 0.25)\n\t\t(filled_areas_thickness no)\n\t\t(keepout\n\t\t\t(tracks not_allowed)\n"
            "\t\t\t(vias not_allowed)\n\t\t\t(pads not_allowed)\n\t\t\t(copperpour not_allowed)\n"
            "\t\t\t(footprints allowed)\n\t\t)\n\t\t(placement\n\t\t\t(enabled no)\n\t\t\t(sheetname \"\")\n\t\t)\n"
            "\t\t(fill\n\t\t\t(thermal_gap 0.5)\n\t\t\t(thermal_bridge_width 0.5)\n\t\t)\n"
            "\t\t(polygon\n\t\t\t(pts\n%s\t\t\t)\n\t\t)\n\t)\n") % (uuid(t["name"] + ":keepout"), pts)


def mark_centre(t):
    """Where the pin-1 mark stands: past the tail's end at contact 1's x, held MARK_EDGE inside the tail's sides
    (the flex past the tail is at least the tail's width); None without a contact 1."""
    first = [p for p in pads(t) if p[0] == "1"]
    if not first:
        return None
    lim = t["width"] / 2 - MARK_W / 2 - MARK_STROKE / 2 - MARK_EDGE
    return (max(-lim, min(lim, first[0][1])), t["length"] + MARK_GAP + MARK_H / 2)


def mark_exemption(t):
    """The Craft_Exempt text when the mark cannot be next to contact 1 by CRAFT-13's rule, else "".

    With staggered rows contact 1 sits in the row at the tip and the next row's lands stand between it and
    every point of the board outside the tail (the tail's fabrication outline spans the flex's width), so no
    mark there is nearer to contact 1 than to contact 2: the mark then shows contact 1's side only."""
    c = mark_centre(t)
    if c is None:
        return ""
    w = t["width"] / 2
    lands = [(n, (x - pw / 2, y - ph / 2, x + pw / 2, y + ph / 2)) for n, x, y, pw, ph in pads(t)]
    if pin1.next_to_pin1(c, (-w, 0, w, t["length"]), lands, "1"):
        return ""
    ys = {r["start"][1] for r in t["rows"]}
    why = ("staggered fingers; contact 1 is in the row at the tip, behind the next row's lands from all of the "
           "board outside the tail" if len(ys) > 1 else
           "contact 1 is too near the tail's side for a mark beside it %s mm from the edge (CRAFT-08)" % num(MARK_EDGE))
    return "CRAFT-13: %s, so the triangle past the tail's end marks contact 1's side" % why


def pin1_mark(t):
    """CRAFT-13: a triangle on F.SilkS past the tail's end at contact 1's x, pointing toward the tip. The tail's
    fabrication outline is its whole width, so the only board beside contact 1 outside it is where the flex
    continues; the mark stands MARK_GAP beyond the connector's end of the tail, 0.15 mm stroke (CRAFT-05)."""
    c = mark_centre(t)
    if c is None:
        return ""
    x, y = c
    pts = ((x, y - MARK_H / 2), (x + MARK_W / 2, y + MARK_H / 2), (x - MARK_W / 2, y + MARK_H / 2))
    xy = "".join("\t\t\t(xy %s %s)\n" % (num(a), num(b)) for a, b in pts)
    return ("\t(fp_poly\n\t\t(pts\n%s\t\t)\n" % xy + stroke(MARK_STROKE)
            + "\t\t(fill no)\n\t\t(layer \"F.SilkS\")\n\t)\n")


MARK_GAP = 0.3   # the mark's tip beyond the tail's length (its courtyard's end), clear of the connector's body
MARK_W = 0.6     # the triangle's base
MARK_H = 0.5     # and its height
MARK_EDGE = 0.5  # the stroke's outer edge from the tail's sides: CRAFT-08's silk-to-edge clearance
MARK_STROKE = 0.15  # CRAFT-05's silk width


def uuid(seed):
    """A stable UUID from a seed, so a rebuild is byte-identical."""
    import hashlib
    h = hashlib.sha1(seed.encode()).hexdigest()
    return "%s-%s-4%s-8%s-%s" % (h[:8], h[8:12], h[13:16], h[17:20], h[20:32])


def footprint(data):
    t = data["tail"]
    w, L = t["width"] / 2, t["length"]
    st = t["stiffener"]
    s_layer = STIFFENER_LAYERS[(st["material"], st["side"])]
    s = "(footprint \"%s\"\n\t(version 20260206)\n\t(generator \"opendap-fpctail\")\n\t(layer \"F.Cu\")\n" % t["name"]
    s += "\t(descr \"%s\")\n\t(tags \"%s\")\n" % (t["description"], t["tags"])
    s += text("Reference", "J**", (0, L + 1.0), "F.Fab")
    s += text("Value", t["name"], (0, L + 2.2), "F.Fab")
    s += text("Datasheet", t["datasheet"], (0, 0), "F.Fab", hide=True)
    s += text("Description", t["description"], (0, 0), "F.Fab", hide=True)
    s += text("Stiffener_t", "", (0, 0), "F.Fab", hide=True)
    if mark_exemption(t):
        s += text("Craft_Exempt", mark_exemption(t), (0, 0), "F.Fab", hide=True)
    s += "\t(attr smd board_only exclude_from_pos_files exclude_from_bom)\n"
    s += "\t(duplicate_pad_numbers_are_jumpers no)\n"
    s += outline(t)
    s += rect((-w, 0), (w, t["coverlay_edge"]), "F.Mask", 0.05, fill=True)
    s += rect((-w, 0), (w, st["length"]), s_layer, 0.1)
    s += text(None, "%s t=${Stiffener_t}" % st["material"], (0, st["length"] / 2), s_layer, size=0.5, thick=0.08)
    s += rect((-w, 0), (w, L), "F.Fab", 0.1)
    s += text(None, "${REFERENCE}", (0, L / 2 + 0.6), "F.Fab", size=0.8, thick=0.12)
    s += rect((-w - 0.25, -0.25), (w + 0.25, L), "F.CrtYd", 0.05)
    s += pin1_mark(t)
    if t.get("back_copper_keepout"):
        s += keepout(t)
    for n, x, y, pw, ph in pads(t):
        s += ("\t(pad \"%s\" smd rect\n\t\t(at %s %s)\n\t\t(size %s %s)\n\t\t(layers \"F.Cu\" \"F.Mask\")\n\t)\n"
              % (n, num(x), num(y), num(pw), num(ph)))
    s += "\t(embedded_fonts no)\n)\n"
    return t["name"], s


def check_data(data, path):
    """The [[checks]] of the data file against the fingers it describes."""
    by = {p[0]: p for p in pads(data["tail"])}
    errors = []
    for c in data.get("checks", []):
        k = c["kind"]
        if k == "pad_count":
            got = len(by)
        elif k == "pitch" or k == "dx":
            got = by[c["b"]][1] - by[c["a"]][1]
        elif k == "dy":
            got = by[c["b"]][2] - by[c["a"]][2]
        elif k == "pad_size":
            got = [by[c["a"]][3], by[c["a"]][4]]
        elif k == "edge":  # a pad edge's distance from the outline side
            p = by[c["a"]]
            got = data["tail"]["width"] / 2 - abs(p[1]) - (0 if c.get("to") == "centre" else p[3] / 2)
        else:
            errors.append("%s: unknown check %s" % (path, k))
            continue
        want = c["value"]
        ok = (all(abs(g - v) < 1e-6 for g, v in zip(got, want)) if isinstance(want, list) else abs(got - want) < 1e-6)
        if not ok:
            errors.append("%s: check %s %s: %s, data says %s" % (path, k, c.get("a", ""), got, want))
    return errors


def main(argv):
    check = "--check" in argv
    out = OUT
    if "--out" in argv:
        out = argv[argv.index("--out") + 1]
    files = [a for a in argv if a.endswith(".toml")] or sorted(glob.glob(os.path.join(TAILS, "*", "*.toml")))
    errors, stale = [], []
    for path in files:
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
        errors += check_data(data, path)
        name, body = footprint(data)
        target = libconfig.inside(os.path.join(out, name + ".kicad_mod"), out)
        if check:
            if not os.path.exists(target) or open(target).read() != body:
                stale.append(target)
        else:
            os.makedirs(out, exist_ok=True)
            with open(target, "w") as fh:
                fh.write(body)
    for e in errors + ["stale: %s (run odw library fpctail)" % s for s in stale]:
        print("fpctail: " + e, file=sys.stderr)
    return 1 if errors or stale else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
