#!/usr/bin/env python3
"""Stencil check: every paste aperture of a board on a uniform stencil, its area ratio and its paste volume.

The aperture is the pad on its side's paste layer, grown by the paste margin KiCad applies (the pad's own, else the
footprint's, else the board's setup: margin + ratio x size, per axis); a custom pad is the polygon of its primitives.
A part marked not fitted (dnp) is left out, as the fab package drops its paste. Through-hole pads carry no paste here
unless their footprint puts them on a paste layer (pin-in-paste), and are then listed with their volume.

Area ratio = aperture area / aperture wall area (perimeter x thickness). The paste releases from the stencil when
the ratio is at least the floor the caller gives (--ratio-min, default 0.66, the value commonly quoted from IPC-7525
for area-ratio release; the standard's text was not read: UNVERIFIED). Volume = area x thickness, before any
transfer efficiency.

Pure Python over core's S-expression model; no KiCad needed. Writes <out>/stencil.csv and stencil.md with --out.
Exit status: 0 every aperture at or over the floor, 1 one or more under it, 2 usage error.
"""
import argparse
import csv
import json
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "core", "kicad"))
from sexpr import kid, kids, parse, val  # noqa: E402


def area_perimeter(shape, w, h, rratio=0.0):
    """Area (mm^2) and perimeter (mm) of a KiCad pad shape of size w x h."""
    if shape == "circle":
        d = min(w, h)
        return math.pi * d * d / 4, math.pi * d
    if shape == "oval":
        a, b = max(w, h), min(w, h)
        return (a - b) * b + math.pi * b * b / 4, 2 * (a - b) + math.pi * b
    if shape == "roundrect":
        r = rratio * min(w, h)
        return w * h - (4 - math.pi) * r * r, 2 * (w + h) - 8 * r + 2 * math.pi * r
    return w * h, 2 * (w + h)                       # rect, trapezoid taken as its box


def polygon_area_perimeter(pts):
    a = p = 0.0
    for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
        a += x1 * y2 - x2 * y1
        p += math.hypot(x2 - x1, y2 - y1)
    return abs(a) / 2, p


def area_ratio(area, perimeter, t):
    return area / (perimeter * t)


def _f(node, name):
    v = val(node, name)
    return None if v is None else float(v)


def _margin(pad, fp, setup):
    """(margin mm, ratio) KiCad applies to the pad's paste: the pad's, else the footprint's, else the board's."""
    m = _f(pad, "solder_paste_margin")
    r = _f(pad, "solder_paste_margin_ratio")
    if m is None:
        m = _f(fp, "solder_paste_margin")
    if r is None:
        r = _f(fp, "solder_paste_margin_ratio")
        r = _f(fp, "solder_paste_ratio") if r is None else r
    if m is None:
        m = _f(setup, "pad_to_paste_clearance") if setup else None
    if r is None:
        r = _f(setup, "pad_to_paste_clearance_ratio") if setup else None
    return m or 0.0, r or 0.0


def _prop(fp, name):
    for p in kids(fp, "property"):
        if len(p) > 2 and p[1] == name:
            return p[2]
    return ""


def apertures(path):
    """Every fitted paste aperture: ref, footprint, pad, side, shape, w, h (after margins), area, perimeter."""
    with open(path, encoding="utf-8") as fh:
        tree = parse(fh.read())
    setup = kid(tree, "setup")
    rows = []
    for fp in kids(tree, "footprint"):
        attr = kid(fp, "attr") or ["attr"]
        if "dnp" in attr[1:]:
            continue
        ref = _prop(fp, "Reference")
        for pad in kids(fp, "pad"):
            layers = kid(pad, "layers") or ["layers"]
            paste = [lay for lay in layers[1:] if isinstance(lay, str) and lay.endswith(".Paste")]
            if not paste:
                continue
            side = "B" if paste[0].startswith("B") else "F"
            kind, shape = pad[2], pad[3]
            size = kid(pad, "size")
            w0, h0 = float(size[1]), float(size[2])
            m, r = _margin(pad, fp, setup)
            w, h = w0 + 2 * (m + r * w0), h0 + 2 * (m + r * h0)
            if shape == "custom":
                area = per = 0.0
                prims = kid(pad, "primitives") or []
                for poly in kids(prims, "gr_poly"):
                    pts = [(float(p[1]), float(p[2])) for p in kids(kid(poly, "pts"), "xy")]
                    a, p = polygon_area_perimeter(pts)
                    area, per = area + a, per + p
                if not area:
                    area, per = area_perimeter(val(kid(pad, "options") or [], "anchor") or "rect", w, h)
            else:
                area, per = area_perimeter(shape, w, h, _f(pad, "roundrect_rratio") or 0.0)
            if area <= 0:
                continue
            rows.append({"ref": ref, "footprint": fp[1], "pad": pad[1], "side": side, "kind": kind, "shape": shape,
                         "w": round(w, 4), "h": round(h, 4), "area": area, "perimeter": per})
    return rows


def matrix(rows, t, floor):
    out = []
    for r in rows:
        ar = area_ratio(r["area"], r["perimeter"], t)
        out.append(dict(r, area_ratio=round(ar, 3), volume_mm3=r["area"] * t,
                        result="pass" if ar >= floor - 1e-9 else "fail"))
    return out


def summary(m, t, floor):
    fails = [r for r in m if r["result"] == "fail"]
    by_fp = {}
    for r in fails:
        k = r["footprint"]
        e = by_fp.setdefault(k, {"footprint": k, "apertures": 0, "min_ratio": 9.0, "refs": set()})
        e["apertures"] += 1
        e["min_ratio"] = min(e["min_ratio"], r["area_ratio"])
        e["refs"].add(r["ref"])
    fps = sorted(({**e, "refs": sorted(e["refs"])} for e in by_fp.values()), key=lambda e: e["min_ratio"])
    big = sorted(m, key=lambda r: -r["volume_mm3"])[:10]
    return {"thickness_mm": t, "ratio_min": floor, "apertures": len(m), "pass": len(m) - len(fails),
            "fail": len(fails), "failing_footprints": fps,
            "largest_volumes": [{k: r[k] for k in ("ref", "pad", "footprint", "w", "h", "volume_mm3")} for r in big]}


def write(out, m, s):
    os.makedirs(out, exist_ok=True)
    cols = ["ref", "footprint", "pad", "side", "kind", "shape", "w", "h", "area", "perimeter", "area_ratio",
            "volume_mm3", "result"]
    with open(os.path.join(out, "stencil.csv"), "w", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        wr.writeheader()
        for r in sorted(m, key=lambda r: (r["area_ratio"], r["ref"], r["pad"])):
            wr.writerow({**r, "area": round(r["area"], 5), "perimeter": round(r["perimeter"], 4),
                         "volume_mm3": round(r["volume_mm3"], 5)})
    with open(os.path.join(out, "stencil.md"), "w") as fh:
        fh.write("# Stencil check: %.3f mm, area ratio >= %.2f\n\n" % (s["thickness_mm"], s["ratio_min"]))
        fh.write("%d apertures: %d pass, %d fail.\n\n" % (s["apertures"], s["pass"], s["fail"]))
        if s["failing_footprints"]:
            fh.write("| Footprint | Apertures under the floor | Lowest ratio | References |\n|---|---|---|---|\n")
            for e in s["failing_footprints"]:
                fh.write("| %s | %d | %.3f | %s |\n" % (e["footprint"], e["apertures"], e["min_ratio"],
                                                     ", ".join(e["refs"][:8]) + (" ..." if len(e["refs"]) > 8 else "")))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="odw pcb stencil", description=__doc__.split("\n")[0])
    ap.add_argument("board", help="the .kicad_pcb")
    ap.add_argument("--thickness", type=float, default=0.10, help="stencil thickness, mm (default 0.10)")
    ap.add_argument("--ratio-min", type=float, default=0.66, help="area-ratio floor (default 0.66)")
    ap.add_argument("--out", help="write stencil.csv and stencil.md here")
    ap.add_argument("--json", action="store_true", help="print the summary as JSON")
    a = ap.parse_args(argv)
    if a.thickness <= 0 or not os.path.isfile(a.board):
        ap.error("a board file and a thickness > 0 are needed")
    m = matrix(apertures(a.board), a.thickness, a.ratio_min)
    s = summary(m, a.thickness, a.ratio_min)
    if a.out:
        write(a.out, m, s)
    if a.json:
        print(json.dumps(s, indent=1))
    else:
        print("stencil %.3f mm: %d apertures, %d under area ratio %.2f" % (a.thickness, s["apertures"], s["fail"],
                                                                          a.ratio_min))
    return 1 if s["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
