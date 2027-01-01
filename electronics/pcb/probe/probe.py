#!/usr/bin/env python3
"""Probe-access check: every net of a board reaches a flying-probe target.

A target is a pad of a footprint the configuration names (`targets`, shell patterns on the footprint's name without
its library), at least `min_target_mm` in its smaller dimension, on a side the probe reaches (`sides`; a through-hole
pad on either). On a flex (`stiffened = true`) a target also lies over a stiffener on the opposite face, which holds
the flex under the probe, and under none on its own face, which would cover it; and no target lies inside a bend
zone (a rule area named BEND...) or within `bend_margin_mm` of one. A net passes with one target (the shorts test of
an assembled board), or with `every_pad = true` when every pad is one (the opens test of a bare board probes each
land); the check lists every pad it turned down and why. Nets without a name (KiCad's unconnected pads) are left out.

Configuration (`opendap.probe/v1`, TOML): sides, min_target_mm, min_target_source, targets, stiffened,
bend_margin_mm, every_pad. Stiffeners are the closed shapes on the layers whose user name carries "Stiffener" (board or
footprint graphics), their face from the name's prefix (F. or B.).

Pure Python over core's S-expression model; no KiCad needed. Writes <out>/probe.csv and probe.md with --out.
Exit status: 0 every net reaches a target, 1 a net does not, 2 usage or configuration error.
"""
import argparse
import csv
import fnmatch
import json
import math
import os
import sys
import tomllib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "core", "kicad"))
from sexpr import kid, kids, parse, val  # noqa: E402

SCHEMA = "opendap.probe/v1"
DEFAULTS = {"sides": ["F", "B"], "min_target_mm": 0.0, "min_target_source": "", "targets": ["*"],
            "stiffened": False, "bend_margin_mm": None, "every_pad": False}
TOL = 0.01


def load_config(path):
    with open(path, "rb") as fh:
        c = tomllib.load(fh)
    if c.get("schema") != SCHEMA:
        raise ValueError("%s: schema is not %s" % (path, SCHEMA))
    out = dict(DEFAULTS)
    out.update({k: v for k, v in c.items() if k != "schema"})
    unknown = set(out) - set(DEFAULTS)
    if unknown:
        raise ValueError("%s: unknown keys %s" % (path, ", ".join(sorted(unknown))))
    return out


def _at(node):
    a = kid(node, "at")
    return float(a[1]), float(a[2]), (float(a[3]) if len(a) > 3 else 0.0)


def _to_board(fp_at, x, y):
    fx, fy, fa = fp_at
    c, s = math.cos(math.radians(fa)), math.sin(math.radians(fa))
    return fx + x * c + y * s, fy - x * s + y * c


def _shape_points(item):
    """A closed shape's outline in its own frame: rect, poly, circle; None for an open one."""
    if item[0] in ("gr_rect", "fp_rect"):
        (x0, y0), (x1, y1) = [(float(n[1]), float(n[2])) for n in (kid(item, "start"), kid(item, "end"))]
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    if item[0] in ("gr_poly", "fp_poly"):
        return [(float(p[1]), float(p[2])) for p in kids(kid(item, "pts"), "xy")]
    if item[0] in ("gr_circle", "fp_circle"):
        (cx, cy), (ex, ey) = [(float(n[1]), float(n[2])) for n in (kid(item, "center"), kid(item, "end"))]
        r = math.hypot(ex - cx, ey - cy)
        return [(cx + r * math.cos(k * math.pi / 16), cy + r * math.sin(k * math.pi / 16)) for k in range(32)]
    return None


def inside(pt, poly, tol=TOL):
    """pt inside the polygon or within tol of its edge."""
    x, y = pt
    c = False
    for i in range(len(poly)):
        (ax, ay), (bx, by) = poly[i - 1], poly[i]
        if seg_dist(pt, (ax, ay), (bx, by)) <= tol:
            return True
        if (by > y) != (ay > y) and x < (ax - bx) * (y - by) / (ay - by) + bx:
            c = not c
    return c


def seg_dist(p, a, b):
    (px, py), (ax, ay), (bx, by) = p, a, b
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy or 1.0)))
    return math.hypot(ax + t * dx - px, ay + t * dy - py)


def poly_dist(p, poly):
    return 0.0 if inside(p, poly, 0.0) else min(seg_dist(p, poly[i - 1], poly[i]) for i in range(len(poly)))


def stiffeners(tree):
    """[(face, polygon)] of every closed shape on a stiffener layer, board frame."""
    names = {}
    for n in kid(tree, "layers")[1:]:
        if isinstance(n, list) and len(n) > 3:
            names[n[1]] = n[3]
    faces = {k: v.split(".")[0] for k, v in names.items() if "Stiffener" in v and v[:2] in ("F.", "B.")}
    out = []
    for item in tree[1:]:
        if isinstance(item, list) and item and item[0] in ("gr_rect", "gr_poly", "gr_circle") \
                and val(item, "layer") in faces:
            pts = _shape_points(item)
            if pts:
                out.append((faces[val(item, "layer")], pts))
    for fp in kids(tree, "footprint"):
        at = _at(fp)
        for item in fp[1:]:
            if isinstance(item, list) and item and item[0] in ("fp_rect", "fp_poly", "fp_circle") \
                    and val(item, "layer") in faces:
                pts = _shape_points(item)
                if pts:
                    out.append((faces[val(item, "layer")], [_to_board(at, x, y) for x, y in pts]))
    return out


def bends(tree):
    out = []
    for z in kids(tree, "zone"):
        name = val(z, "name") or ""
        if name.upper().startswith("BEND"):
            for poly in kids(z, "polygon"):
                out.append((name, [(float(p[1]), float(p[2])) for p in kids(kid(poly, "pts"), "xy")]))
    return out


def pads(tree):
    """Every pad with a named net: net, ref, footprint name, pad number, side(s), size, centre (board frame)."""
    out = []
    for fp in kids(tree, "footprint"):
        attr = kid(fp, "attr") or ["attr"]
        if "dnp" in attr[1:]:
            continue
        ref = next((p[2] for p in kids(fp, "property") if len(p) > 2 and p[1] == "Reference"), "")
        name = fp[1].split(":", 1)[-1]
        at = _at(fp)
        for pad in kids(fp, "pad"):
            net = kid(pad, "net")
            netname = (net[2] if len(net) > 2 else net[1]) if net and len(net) > 1 else ""  # KiCad 10: (net "N")
            if not netname or netname.startswith("unconnected-"):
                continue
            layers = [x for x in (kid(pad, "layers") or ["layers"])[1:] if isinstance(x, str)]
            sides = sorted({s for s in ("F", "B") if any(x in ("%s.Cu" % s, "*.Cu") for x in layers)})
            if not sides:
                continue
            size = kid(pad, "size")
            px, py, _ = _at(pad)
            out.append({"net": netname, "ref": ref, "footprint": name, "pad": pad[1],
                        "sides": sides, "size": min(float(size[1]), float(size[2])), "at": _to_board(at, px, py)})
    return out


def judge(p, cfg, stiff, bend):
    """None when the pad is a target, else why not."""
    if not any(fnmatch.fnmatchcase(p["footprint"], g) for g in cfg["targets"]):
        return "footprint not a target"
    if p["size"] + 1e-9 < cfg["min_target_mm"]:
        return "%.2f mm under the %.2f mm target" % (p["size"], cfg["min_target_mm"])
    sides = [s for s in p["sides"] if s in cfg["sides"]]
    if not sides:
        return "on side %s, not probed" % "/".join(p["sides"])
    m = cfg.get("bend_margin_mm")
    if m is not None:
        for name, poly in bend:
            if poly_dist(p["at"], poly) <= m:
                return "in bend zone %s or its %.1f mm margin" % (name, m)
    if cfg["stiffened"]:
        ok = [s for s in sides if not any(f == s and inside(p["at"], q) for f, q in stiff)]
        if not ok:
            return "covered by a stiffener on its own face"
        if not any(f != s and inside(p["at"], q) for s in ok for f, q in stiff):
            return "over no stiffener on the opposite face"
    return None


def check(board, cfg):
    with open(board, encoding="utf-8") as fh:
        tree = parse(fh.read())
    stiff, bend = stiffeners(tree), bends(tree)
    nets = {}
    for p in pads(tree):
        nets.setdefault(p["net"], []).append(p)
    rows = []
    for net in sorted(nets):
        good, bad = [], []
        for p in nets[net]:
            why = judge(p, cfg, stiff, bend)
            key = "%s.%s" % (p["ref"], p["pad"])
            (bad.append("%s: %s" % (key, why)) if why else good.append(key))
        ok = not bad if cfg["every_pad"] else bool(good)
        rows.append({"net": net, "state": "pass" if ok else "fail", "targets": good,
                     "why": "" if ok else "; ".join(bad)})
    return rows


def write(out, rows, cfg):
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "probe.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Net", "State", "Targets", "Why"])
        for r in rows:
            w.writerow([r["net"], r["state"], " ".join(r["targets"]), r["why"]])
    with open(os.path.join(out, "probe.md"), "w", encoding="utf-8") as fh:
        fh.write("# Probe access\n\nTarget: %s pads, %.2f mm or larger (%s), sides %s%s.\n\n"
                 % (", ".join(cfg["targets"]), cfg["min_target_mm"], cfg["min_target_source"] or "no source",
                    "/".join(cfg["sides"]), "; over a stiffener, clear of bends" if cfg["stiffened"] else ""))
        fh.write("| Net | State | Targets | Why |\n|---|---|---|---|\n")
        for r in rows:
            fh.write("| %s | %s | %s | %s |\n" % (r["net"], r["state"], " ".join(r["targets"][:4])
                                                 + (" …" if len(r["targets"]) > 4 else ""), r["why"]))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="odw pcb probe", description=__doc__.split("\n")[0])
    ap.add_argument("board", help="the .kicad_pcb")
    ap.add_argument("--config", required=True, help="the probe configuration (opendap.probe/v1)")
    ap.add_argument("--out", help="write probe.csv and probe.md here")
    ap.add_argument("--json", action="store_true", help="print the summary as JSON")
    a = ap.parse_args(argv)
    if not os.path.isfile(a.board):
        ap.error("no board %s" % a.board)
    try:
        cfg = load_config(a.config)
    except (OSError, ValueError, tomllib.TOMLDecodeError) as e:
        ap.error(str(e))
    rows = check(a.board, cfg)
    fail = [r for r in rows if r["state"] == "fail"]
    if a.out:
        write(a.out, rows, cfg)
    if a.json:
        print(json.dumps({"nets": len(rows), "fail": len(fail), "rows": rows}, indent=1))
    else:
        print("probe: %d nets, %d without a target" % (len(rows), len(fail)))
        for r in fail:
            print("  %s: %s" % (r["net"], r["why"]))
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
