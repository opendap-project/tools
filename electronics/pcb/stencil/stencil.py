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

Step stencil (--step-thickness T): --step REF,... prints the listed parts at T, each in its own pocket, and step.py
checks that every other aperture on their side keeps the step edge's keep-out (--keepout, default 36 x the step
depth, UNVERIFIED: see step.py); --pocket takes a rectangle (F:X0,Y0,X1,Y1) or auto:REF,... (the smallest rectangle
round those parts whose boundary clears K), prints everything inside at T and checks the keep-out at its boundary
only; pockets on one side that overlap fail (draw one pocket over both), and a land under K between two is a warning
(no minimum published). stencil.md and the JSON summary list what breaks it.

Pure Python over core's S-expression model; no KiCad needed. Writes <out>/stencil.csv and stencil.md with --out.
Exit status: 0 every aperture at or over the floor and no keep-out fails, 1 otherwise, 2 usage error.
"""
import argparse
import csv
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # odw-pcb runs engines with -P, which leaves this folder off sys.path
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "core", "kicad"))
from sexpr import kid, kids, parse, val  # noqa: E402

import step  # noqa: E402  (this folder)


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


def _place(fp, pad, w, h):
    """The aperture's centre in board coordinates and its box's half extents (KiCad: y down, angles counter-clockwise
    on screen; a pad's angle in a board file already includes its footprint's)."""
    fat, pat = kid(fp, "at"), kid(pad, "at")
    fx, fy = float(fat[1]), float(fat[2])
    fa = math.radians(float(fat[3])) if len(fat) > 3 else 0.0
    px, py = float(pat[1]), float(pat[2])
    pa = math.radians(float(pat[3])) if len(pat) > 3 else 0.0
    c, s = math.cos(fa), math.sin(fa)
    cx, cy = fx + px * c + py * s, fy - px * s + py * c
    hx = abs(w / 2 * math.cos(pa)) + abs(h / 2 * math.sin(pa))
    hy = abs(w / 2 * math.sin(pa)) + abs(h / 2 * math.cos(pa))
    return round(cx, 6), round(cy, 6), round(hx, 6), round(hy, 6)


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
            cx, cy, hx, hy = _place(fp, pad, w, h)
            rows.append({"ref": ref, "footprint": fp[1], "pad": pad[1], "side": side, "kind": kind, "shape": shape,
                         "w": round(w, 4), "h": round(h, 4), "area": area, "perimeter": per,
                         "cx": cx, "cy": cy, "hx": hx, "hy": hy})
    return rows


def matrix(rows, t, floor, step_refs=(), step_t=None, step_keys=()):
    """Each aperture's ratio and volume at the stencil's thickness, or the step's for a stepped part or an aperture in
    a pocket (step_keys: (side, ref, pad))."""
    out = []
    for r in rows:
        stepped = r["ref"] in step_refs or (r["side"], r["ref"], r["pad"]) in step_keys
        tt = step_t if stepped and step_t else t
        ar = area_ratio(r["area"], r["perimeter"], tt)
        out.append(dict(r, thickness=tt, area_ratio=round(ar, 3), volume_mm3=r["area"] * tt,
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


def write_step(fh, s):
    st = s.get("step")
    if not st:
        return
    fh.write("\n## Step to %.3f mm over %s, keep-out %.3f mm\n\n" % (st["thickness_mm"], ", ".join(st["refs"]),
                                                                    st["keepout_mm"]))
    fh.write("%d apertures closer than 2K: %d fail (under K), %d warn.\n\n" % (
        len(st["near"]), sum(e["result"] == "fail" for e in st["near"]), sum(e["result"] == "warn" for e in st["near"])))
    if st["near"]:
        fh.write("| Stepped | Near | Pad | Gap (mm) | Result |\n|---|---|---|---|---|\n")
        for e in st["near"]:
            fh.write("| %s | %s | %s | %.3f | %s |\n" % (e["stepped"], e["near"], e["pad"], e["gap"], e["result"]))


def write_pockets(fh, s):
    for p in s.get("pockets", []):
        x0, y0, x1, y1 = p["rect"]
        fh.write("\n## Pocket %s: %s side, x %.3f to %.3f, y %.3f to %.3f (%.2f x %.2f mm), keep-out %.3f mm\n\n" % (
            p["spec"], p["side"], x0, x1, y0, y1, x1 - x0, y1 - y0, p["keepout_mm"]))
        fh.write("%d apertures of %d parts inside (%s); inner clearance %.3f mm; %d keep-out fails.\n" % (
            p["apertures"], len(p["parts"]), ", ".join(p["parts"]), p["inner_clearance"], p["fail"]))
        if p["issues"]:
            fh.write("\n| Part | Pad | Where | Gap (mm) |\n|---|---|---|---|\n")
            for e in p["issues"]:
                fh.write("| %s | %s | %s | %.3f |\n" % (e["ref"], e["pad"], e["where"], e["gap"]))


def write_lands(fh, s):
    if s.get("pocket_lands"):
        fh.write("\n## Land between pockets\n\n| Pocket | Pocket | Land (mm) | Result |\n|---|---|---|---|\n")
        for e in s["pocket_lands"]:
            fh.write("| %s | %s | %.3f | %s |\n" % (e["a"], e["b"], e["land"], e["result"]))


def write(out, m, s):
    os.makedirs(out, exist_ok=True)
    cols = ["ref", "footprint", "pad", "side", "kind", "shape", "w", "h", "thickness", "area", "perimeter", "area_ratio",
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
        write_step(fh, s)
        write_pockets(fh, s)
        write_lands(fh, s)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="odw pcb stencil", description=__doc__.split("\n")[0])
    ap.add_argument("board", help="the .kicad_pcb")
    ap.add_argument("--thickness", type=float, default=0.10, help="stencil thickness, mm (default 0.10)")
    ap.add_argument("--ratio-min", type=float, default=0.66, help="area-ratio floor (default 0.66)")
    ap.add_argument("--out", help="write stencil.csv and stencil.md here")
    ap.add_argument("--json", action="store_true", help="print the summary as JSON")
    ap.add_argument("--step", help="stepped parts, comma-separated references")
    ap.add_argument("--step-thickness", type=float, help="the step's thickness, mm")
    ap.add_argument("--keepout", type=float, help="step edge keep-out K, mm (default 36 x the step depth)")
    ap.add_argument("--pocket", action="append", default=[],
                    help="a step pocket: F:X0,Y0,X1,Y1 or B:... (board mm), or auto:REF[,REF...] (repeatable)")
    a = ap.parse_args(argv)
    if a.thickness <= 0 or not os.path.isfile(a.board):
        ap.error("a board file and a thickness > 0 are needed")
    refs = set(filter(None, (a.step or "").split(",")))
    if bool(refs or a.pocket) != bool(a.step_thickness) or (a.step_thickness is not None and a.step_thickness <= 0):
        ap.error("--step or --pocket and --step-thickness (> 0) go together")
    rows = apertures(a.board)
    k = None
    if a.step_thickness:
        k = a.keepout if a.keepout is not None else step.default_keepout(a.thickness, a.step_thickness)
    pockets = []
    try:
        for spec in a.pocket:
            p = step.parse_pocket(spec)
            if p["rect"] is None:
                p = step.auto_pocket(rows, p["refs"], k)
            pockets.append(dict(step.check_pocket(rows, p, k), spec=spec))
    except ValueError as e:
        ap.error(str(e))
    keys = {(p["side"], ref, pad) for p in pockets for ref, pad in p["inside"]}
    m = matrix(rows, a.thickness, a.ratio_min, refs, a.step_thickness, keys)
    s = summary(m, a.thickness, a.ratio_min)
    if pockets:
        s["pockets"] = [{"spec": p["spec"], "side": p["side"], "rect": list(p["rect"]), "keepout_mm": k,
                         "parts": sorted({ref for ref, _ in p["inside"]}), "apertures": len(p["inside"]),
                         "inner_clearance": p["inner_clearance"], "issues": p["issues"],
                         "fail": len(p["issues"])} for p in pockets]
        s["pocket_lands"] = step.lands(pockets, k)
    if refs:
        try:
            near = step.keepout(rows, refs, k)
        except ValueError as e:
            ap.error(str(e))
        s["step"] = {"refs": sorted(refs), "thickness_mm": a.step_thickness, "keepout_mm": k, "near": near,
                     "fail": sum(e["result"] == "fail" for e in near)}
    if a.out:
        write(a.out, m, s)
    if a.json:
        print(json.dumps(s, indent=1))
    else:
        print("stencil %.3f mm: %d apertures, %d under area ratio %.2f" % (a.thickness, s["apertures"], s["fail"],
                                                                          a.ratio_min))
        if refs:
            print("step %.3f mm over %d parts: %d apertures under the %.3f mm keep-out, %d under twice it" % (
                a.step_thickness, len(refs), s["step"]["fail"], s["step"]["keepout_mm"], len(s["step"]["near"])))
        for p in s.get("pockets", []):
            x0, y0, x1, y1 = p["rect"]
            print("pocket %s: %s x0 %.3f y0 %.3f x1 %.3f y1 %.3f (%.2f x %.2f mm), %d parts, %d apertures, %d keep-out "
                  "fails" % (p["spec"], p["side"], x0, y0, x1, y1, x1 - x0, y1 - y0, len(p["parts"]), p["apertures"],
                             p["fail"]))
        for e in s.get("pocket_lands", []):
            print("pockets %s and %s: %s" % (e["a"], e["b"], "overlap: draw one pocket over both" if e["result"] ==
                                              "merge" else "land %.3f mm, under the keep-out" % e["land"]))
    bad = (s["fail"] or s.get("step", {}).get("fail") or any(p["fail"] for p in s.get("pockets", []))
           or any(e["result"] == "merge" for e in s.get("pocket_lands", [])))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
