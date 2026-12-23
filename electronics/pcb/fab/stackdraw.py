#!/usr/bin/env python3
"""The fab package's stack-up drawing: each layer of an `odw stackup` file (format v1 or v2) with its
thickness, material and Dk, the via structure read from the file's `build` text, the regions of a
flexible circuit (format v2: a stiffened tail, a bend) and the impedance table.

Usage:
    stackdraw.py STACKUP.toml OUT.svg [--title TITLE]

Writes OUT.svg, then OUT.pdf with rsvg-convert; without rsvg-convert it warns and keeps the SVG.
Exit status: 0 written, 1 the PDF conversion failed, 2 usage or file error.
"""

from __future__ import annotations

import html
import os
import re
import shutil
import subprocess
import sys
import tomllib

COLOURS = {"copper": "#b87333", "dielectric": "#e9e4d4", "mask": "#3d6b5a", "coverlay": "#d8b45a",
           "adhesive": "#f4efe1", "shield": "#5b6470", "stiffener": "#a9b4bf", "ink": "#1b1d1f",
           "rule": "#9aa0a6", "via": "#7a4a1f", "paper": "#ffffff"}
FONT = "font-family='Inter, Helvetica, Arial, sans-serif'"


def _t(x, y, s, size=11, anchor="start", weight="normal", fill=None):
    return ("<text x='%.1f' y='%.1f' %s font-size='%d' text-anchor='%s' font-weight='%s' fill='%s'>%s</text>"
            % (x, y, FONT, size, anchor, weight, fill or COLOURS["ink"], html.escape(str(s))))


def _heights(layers):
    """Drawn height of each layer (px): proportional, with a floor so thin layers stay legible."""
    return [max(16.0, lay["thickness_um"] * 0.11) for lay in layers]


def via_columns(stack):
    """[(label, [(first, last), ...])] via columns from the stack-up's `build` text, any build: each
    layer chain `La-Lb[-Lc...]` in a clause naming "through" is a through via, any other chain is a
    laser chain, stacked when it spans more than one layer pair (one segment per pair)."""
    cols = []
    for clause in re.split(r"[,;]", stack.get("build", "")):
        for chain in re.findall(r"L\d+(?:-L\d+)+", clause):
            layers = chain.split("-")
            if "through" in clause:
                cols.append(("through " + chain, [(layers[0], layers[-1])]))
            else:
                kind = "stacked laser " if len(layers) > 2 else "laser "
                cols.append((kind + chain, list(zip(layers, layers[1:]))))
    return cols


def drill_pairs(stack):
    """The build's drill pairs, one drill file each: ["L1-L2 laser", ..., "L1-L6 through"]."""
    return ["%s-%s %s" % (a, b, "through" if label.startswith("through") else "laser")
            for label, segs in via_columns(stack) for a, b in segs]


def main_layers(stack):
    """The main stack: every layer but the region-only ones (stiffeners and their tape, format v2)."""
    return [lay for lay in stack["layer"] if not lay.get("region_only", lay["type"] == "stiffener")]


def _layer_rows(layers, x0, y0, bar):
    out, ys, y = [], {}, y0
    for lay, h in zip(layers, _heights(layers)):
        fill = COLOURS.get(lay["type"], COLOURS["dielectric"])
        out.append("<rect x='%.1f' y='%.1f' width='%.1f' height='%.1f' fill='%s' stroke='%s' stroke-width='0.5'/>"
                   % (x0, y, bar, h, fill, COLOURS["rule"]))
        ys[lay["name"]] = (y, y + h)
        out.append(_t(x0 + bar + 14, y + h / 2 + 4, "%s  %g um" % (lay["name"], lay["thickness_um"]), 11,
                      weight="bold" if lay["type"] in ("copper", "shield") else "normal"))
        er = "  Dk %.2f" % lay["er"] if "er" in lay else ""
        kind = "" if lay["type"] in ("copper", "dielectric") else lay["type"] + ": "
        out.append(_t(x0 + bar + 130, y + h / 2 + 4, (kind + lay.get("material", "") + er)[:140], 9))
        y += h
    return out, ys, y


def _vias(stack, ys, x0, y0, bar):
    out = []
    cols = [c for c in via_columns(stack) if all(a in ys and b in ys for a, b in c[1])]
    step = bar / (len(cols) + 1)
    for i, (label, segs) in enumerate(cols):
        cx = x0 + step * (i + 1)
        for a, b in segs:
            top, bot = min(ys[a][0], ys[b][0]), max(ys[a][1], ys[b][1])
            w = 12 if label.startswith("stacked") else 8
            out.append("<rect x='%.1f' y='%.1f' width='%d' height='%.1f' fill='%s' stroke='%s' stroke-width='1'/>"
                       % (cx - w / 2, top, w, bot - top, COLOURS["via"], COLOURS["paper"]))
        out.append(_t(cx, y0 - 8 - 13 * (i % 2), label, 9, anchor="middle"))
    return out


def _regions(stack, x0, y):
    regions = stack.get("region", [])
    if not regions:
        return [], y
    by = {lay["name"]: lay["thickness_um"] for lay in stack["layer"]}
    out = [_t(x0, y, "Regions (thickness by area)", 12, weight="bold")]
    for r in regions:
        y += 16
        t = sum(by[n] for n in r["layers"])
        extra = [n for n in r["layers"] if n not in {lay["name"] for lay in main_layers(stack)}]
        out.append(_t(x0, y, "%s: %.3f mm%s" % (r["name"], t / 1000.0,
                                                 ("  (adds %s)" % ", ".join(extra)) if extra else ""), 10))
    return out, y + 30


def _classes(stack, x0, y):
    out = [_t(x0, y, "Impedance classes (target +/-tolerance; width and gap as designed, before the fab's "
                     "adjustment)", 12, weight="bold")]
    cols_x = [x0, x0 + 90, x0 + 360, x0 + 420, x0 + 500, x0 + 590, x0 + 670, x0 + 750]
    y += 20
    for cx, hd in zip(cols_x, ["Class", "Net classes", "Layer", "Ref.", "Target", "Width um", "Gap um", "Calc."]):
        out.append(_t(cx, y, hd, 10, weight="bold"))
    for c in stack.get("class", []):
        y += 16
        gap = c.get("gap_um", "%s coplanar" % c["coplanar_gap_um"] if "coplanar_gap_um" in c else "")
        row = [c["name"], ", ".join(c.get("netclasses", []))[:44], c["layer"], "/".join(c.get("reference", [])),
               "%g ohm %s +/-%g %%" % (c["target_ohm"], "diff" if c["type"] == "diff" else "SE",
                                       c.get("tolerance_pct", 10)),
               "%g" % c["width_um"] if "width_um" in c else "-", "%s" % gap,
               "%g" % c["z_ohm"] if "z_ohm" in c else "-"]
        for cx, v in zip(cols_x, row):
            out.append(_t(cx, y, v, 9))
    return out, y


def stackup_svg(stack, title=""):
    layers = main_layers(stack)
    x0, y0, bar = 40.0, 84.0, 330.0
    total = sum(lay["thickness_um"] for lay in layers)
    out, ys, y = _layer_rows(layers, x0, y0, bar)
    out.append(_t(x0, y + 22, "Total %g um (%.3f mm) as pressed and finished; drawn not to scale (thin layers "
                              "widened)." % (total, total / 1000.0), 10))
    out += _vias(stack, ys, x0, y0, bar)
    reg, ty = _regions(stack, x0, y + 56)
    out += reg
    cls, ty = _classes(stack, x0, ty if reg else y + 56)
    out += cls
    head = _t(x0, 28, "%s: stack-up, vias and impedance" % (title or stack.get("name", "")), 16, weight="bold")
    sub = _t(x0, 46, stack.get("build", ""), 10)
    height = ty + 30
    return ("<svg xmlns='http://www.w3.org/2000/svg' width='1100' height='%d' viewBox='0 0 1100 %d'>"
            "<rect width='100%%' height='100%%' fill='%s'/>%s%s%s</svg>\n"
            % (height, height, COLOURS["paper"], head, sub, "".join(out)))


def draw(stackup_toml, out_svg, title=""):
    """Write OUT_SVG and, with rsvg-convert, the PDF beside it. Returns the paths written."""
    with open(stackup_toml, "rb") as fh:
        stack = tomllib.load(fh)
    with open(out_svg, "w", encoding="utf-8") as fh:
        fh.write(stackup_svg(stack, title))
    conv = shutil.which("rsvg-convert")
    if not conv:
        print("WARNING: rsvg-convert not found: the stack-up is SVG only (env/setup.sh installs librsvg)",
              file=sys.stderr)
        return [out_svg]
    pdf = out_svg[:-4] + ".pdf" if out_svg.endswith(".svg") else out_svg + ".pdf"
    subprocess.run([conv, "-f", "pdf", "-o", pdf, out_svg], check=True)
    return [out_svg, pdf]


def main(argv):
    pos = [a for i, a in enumerate(argv) if not a.startswith("--") and (i == 0 or argv[i - 1] != "--title")]
    if "-h" in argv or "--help" in argv:
        print(__doc__)
        return 0
    if len(pos) != 2:
        print("stackdraw.py: usage: stackdraw.py STACKUP.toml OUT.svg [--title TITLE]", file=sys.stderr)
        return 2
    title = argv[argv.index("--title") + 1] if "--title" in argv else ""
    try:
        for p in draw(pos[0], pos[1], title):
            print(os.path.basename(p))
    except (OSError, tomllib.TOMLDecodeError, KeyError) as e:
        print("stackdraw.py: %s: %s" % (pos[0], e), file=sys.stderr)
        return 2
    except subprocess.CalledProcessError as e:
        print("stackdraw.py: rsvg-convert failed: %s" % e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
