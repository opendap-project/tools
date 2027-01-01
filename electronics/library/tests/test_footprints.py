#!/usr/bin/env python3
"""The footprint checks of the library suites (test_library.py has the full list): the drawing values, the
craft standard's footprint rules (courtyard, silk, texts, the pin-1 mark next to pin 1, the anchor), and custom
and polygon pads as KiCad loads them."""

from __future__ import annotations

import math
import os
import tempfile
import unittest

import libenv  # noqa: F401  the library under test (ODAP_LIBRARY_DATA, ODAP_LIBRARY_OUT)
from libcheck import (  # noqa: E402
    EPS, PARTS, find, fp_path, is_copper_pad, kicadcli, kigen, next_to_pin1,
    one, parse, read_fp, rect_of, seg_rect_dist,
)


class Footprints(unittest.TestCase):
    def test_drawing_values(self):
        for part in PARTS:
            _, pads = read_fp(fp_path(part))
            lands = [p for p in pads if is_copper_pad(p)]
            self.assertTrue(part.get("checks"), "%s: no [[checks]]" % part["part"]["mpn"])
            for c in part.get("checks", []):
                with self.subTest(part=part["part"]["mpn"], check=c):
                    def pad(n):
                        found = [p for p in lands if p["number"] == str(n)]
                        self.assertTrue(found, "no pad %s" % n)
                        # a land drawn as several copper pieces: the largest is the land's main pad
                        return max(found, key=lambda p: p["size"][0] * p["size"][1])
                    tol = c.get("tolerance", 0.005)
                    k = c["kind"]
                    if k == "pad_count":
                        self.assertEqual(len([p for p in lands if p["number"] or c.get("include_unnumbered")]), c["value"])
                        continue
                    if k == "drill":  # every plated hole of pad a (vias in an exposed pad) at this drill
                        holes = [p for p in pads if p["number"] == str(c["a"]) and p["kind"] == "thru_hole"]
                        self.assertTrue(holes, "pad %s has no plated hole" % c["a"])
                        for h in holes:
                            d = [float(x) for x in h["drill"][1:] if not str(x).isalpha()]
                            self.assertAlmostEqual(d[0], c["value"], delta=tol)
                        continue
                    a = pad(c["a"])
                    if k == "ring":  # a copper ring's inner and outer radius
                        self.assertTrue(a.get("rings"), "pad %s has no ring" % c["a"])
                        _, ri, ro = a["rings"][0]
                        self.assertAlmostEqual(ri, c["value"][0], delta=tol)
                        self.assertAlmostEqual(ro, c["value"][1], delta=tol)
                        continue
                    if k == "ring_dy":  # pad a's centre below the centre of pad b's ring
                        (_, cy), _, _ = pad(c["b"])["rings"][0]
                        self.assertAlmostEqual(a["at"][1] - cy, c["value"], delta=tol)
                        continue
                    if k == "pad_size":
                        self.assertAlmostEqual(a["size"][0], c["value"][0], delta=tol)
                        self.assertAlmostEqual(a["size"][1], c["value"][1], delta=tol)
                        continue
                    b = pad(c["b"])
                    dx, dy = b["at"][0] - a["at"][0], b["at"][1] - a["at"][1]
                    got = {"pitch": math.hypot(dx, dy), "dx": dx, "dy": dy}[k]
                    self.assertAlmostEqual(got, c["value"], delta=tol)

    def test_pads_as_transcribed(self):
        for part in PARTS:
            with self.subTest(part=part["part"]["mpn"]):
                want, _, _, _, _ = kigen.frame(part)
                _, pads = read_fp(fp_path(part))
                self.assertEqual(len(want), len(pads))
                key = lambda p: (str(p["number"]), round(p["at"][0], 4), round(p["at"][1], 4))
                for w, g in zip(sorted(want, key=key), sorted(pads, key=key)):
                    self.assertEqual(key(w), key(g))
                    self.assertAlmostEqual(w["size"][0], g["size"][0], places=4)
                    self.assertAlmostEqual(w["size"][1], g["size"][1], places=4)

    def test_craft(self):
        for part in PARTS:
            mpn = part["part"]["mpn"]
            with self.subTest(part=mpn):
                n, pads = read_fp(fp_path(part))
                lands = [p for p in pads if is_copper_pad(p) or p["kind"] == "np_thru_hole"]
                _, body, _, _, _ = kigen.frame(part)
                # courtyard (KLC F5.3)
                crt = [r for r in find(n, "fp_rect") if one(r, "layer")[1] == "F.CrtYd"]
                self.assertEqual(len(crt), 1)
                c = crt[0]
                cb = (float(one(c, "start")[1]), float(one(c, "start")[2]), float(one(c, "end")[1]), float(one(c, "end")[2]))
                for p in lands:
                    r = rect_of(p)
                    self.assertTrue(cb[0] <= r[0] + EPS and cb[1] <= r[1] + EPS and cb[2] >= r[2] - EPS and cb[3] >= r[3] - EPS, p["number"])
                self.assertTrue(cb[0] <= body[0] and cb[1] <= body[1] and cb[2] >= body[2] and cb[3] >= body[3])
                # silk strokes and clearance (CRAFT-05, CRAFT-07)
                silk = [l for l in find(n, "fp_line") if one(l, "layer")[1] == "F.SilkS"]
                for l in silk:
                    w = float(one(one(l, "stroke"), "width")[1])
                    self.assertAlmostEqual(w, 0.15, places=4)
                    a = (float(one(l, "start")[1]), float(one(l, "start")[2]))
                    b = (float(one(l, "end")[1]), float(one(l, "end")[2]))
                    for p in pads:   # paste-only apertures too: KiCad measures silk to every pad
                        self.assertGreaterEqual(seg_rect_dist(a, b, rect_of(p)) - w / 2, 0.15 - EPS, "silk near pad %s" % p["number"])
                    # an edge connector's silk stops 0.5 mm inside its mating face (CRAFT-08)
                    side = part["footprint"].get("mating_side")
                    if side:
                        k = {"left": 0, "top": 1, "right": 2, "bottom": 3}[side]
                        for x, y in (a, b):
                            d = ((x, y)[k % 2] - body[k]) * (1 if k < 2 else -1)
                            self.assertGreaterEqual(d - w / 2, kigen.SILK_EDGE_CLR - EPS, "silk near the mating face")
                # pin-1 mark (CRAFT-13): a filled silk polygon next to pin 1 (next_to_pin1)
                marks = [pl for pl in find(n, "fp_poly") if one(pl, "layer")[1] == "F.SilkS" and one(pl, "fill")[1] == "yes"]
                first = kigen.pin1_number(part)
                if len({p["number"] for p in lands if p["number"]}) < 2:
                    # one land (a spring contact, a test pad): nothing to tell apart, so no mark (CRAFT-13
                    # covers polarised parts) and no courtyard grown for one
                    self.assertFalse(marks, "a one-land part carries a pin-1 mark")
                elif part["footprint"].get("polarised") is False:
                    # a land of a non-polarised part (lands.py: an inductor, a shunt, a switch): no mark
                    self.assertFalse(marks, "a non-polarised land carries a pin-1 mark")
                elif any(p["number"] == first for p in lands):
                    self.assertTrue(marks, "no pin-1 mark")
                    pts = [(float(x[1]), float(x[2])) for x in find(one(marks[0], "pts"), "xy")]
                    centre = ((min(p[0] for p in pts) + max(p[0] for p in pts)) / 2,
                              (min(p[1] for p in pts) + max(p[1] for p in pts)) / 2)
                    numbered = [(str(p["number"]), rect_of(p)) for p in lands if p["number"]]
                    # a land enclosed by other lands cannot be marked by the rule: the footprint then says so
                    exempt = [pr for pr in find(n, "property") if pr[1] == "Craft_Exempt"]
                    ok = next_to_pin1(centre, body, numbered, first)
                    self.assertEqual(bool(exempt), not ok, "pin-1 mark not next to pad %s, and no exemption" % first)
                    if exempt:
                        self.assertTrue(exempt[0][2].startswith("CRAFT-13: "), exempt[0][2])
                    for p in lands:
                        r = rect_of(p, 0.15)
                        self.assertFalse(any(r[0] < x < r[2] and r[1] < y < r[3] for x, y in pts), "pin-1 mark near pad %s" % p["number"])
                # the courtyard covers every silk mark (KLC F5.3 bounds the part with its courtyard), so a
                # neighbour placed courtyard to courtyard never meets the mark with its own silk
                for pl in marks:
                    for x, y in [(float(v[1]), float(v[2])) for v in find(one(pl, "pts"), "xy")]:
                        self.assertTrue(cb[0] <= x + EPS and cb[1] <= y + EPS and cb[2] >= x - EPS and cb[3] >= y - EPS,
                                        "silk mark outside the courtyard at (%g, %g)" % (x, y))
                # the fab outline's pin-1 chamfer (KLC F5.2) is at the body corner on pin 1's side
                if not part["footprint"].get("fab_outline") and any(p["number"] == first for p in lands):
                    want = kigen.chamfer_corner(body, [p for p in lands if p["number"] == first][0]["at"])
                    fab = [pl for pl in find(n, "fp_poly") if one(pl, "layer")[1] == "F.Fab"]
                    self.assertTrue(fab, "no fab outline")
                    pts = {(round(float(x[1]), 4), round(float(x[2]), 4)) for x in find(one(fab[0], "pts"), "xy")}
                    corners = {(round(body[i], 4), round(body[j], 4)) for i in (0, 2) for j in (1, 3)}
                    self.assertEqual(corners - pts, {(round(want[0], 4), round(want[1], 4))}, "chamfer not at pin 1")
                # texts (CRAFT-02, CRAFT-11)
                props = {p[1]: p for p in find(n, "property")}
                ref = props["Reference"]
                self.assertEqual(one(ref, "layer")[1], "F.SilkS")
                f = one(one(ref, "effects"), "font")
                self.assertEqual((float(one(f, "size")[1]), float(one(f, "thickness")[1])), (1.0, 0.15))
                fabref = [t for t in find(n, "fp_text") if t[2] == "${REFERENCE}" and one(t, "layer")[1] == "F.Fab"]
                self.assertTrue(fabref)
                # anchor (CRAFT-15)
                if part["footprint"].get("attr", "smd") == "smd":
                    self.assertAlmostEqual((body[0] + body[2]) / 2, 0, places=4)
                    self.assertAlmostEqual((body[1] + body[3]) / 2, 0, places=4)


# CRAFT-130: KLC S6.1 designators, plus NT (net tie) and FID (fiducial)
class Pin1Geometry(unittest.TestCase):
    """CRAFT-13 "next to pin 1" runs to the lands' edges: a long pin-1 land counts along its length."""

    def test_long_pin1_land(self):
        # TI RGX0011A (TPS62136RGXR): pin 1 is a 2.5 mm bar; its triangle sits past the bar's left end,
        # where pin 11's pad centre is nearer than pin 1's
        part = next(p for p in PARTS if p["part"]["mpn"] == "TPS62136RGXR")
        n, pads = read_fp(fp_path(part))
        _, body, _, _, _ = kigen.frame(part)
        mark = [pl for pl in find(n, "fp_poly") if one(pl, "layer")[1] == "F.SilkS" and one(pl, "fill")[1] == "yes"][0]
        pts = [(float(x[1]), float(x[2])) for x in find(one(mark, "pts"), "xy")]
        centre = ((min(p[0] for p in pts) + max(p[0] for p in pts)) / 2, (min(p[1] for p in pts) + max(p[1] for p in pts)) / 2)
        lands = [(str(p["number"]), rect_of(p)) for p in pads if is_copper_pad(p) and p["number"]]
        self.assertTrue(next_to_pin1(centre, body, lands, "1"))
        by_centre = min(lands, key=lambda nr: math.hypot((nr[1][0] + nr[1][2]) / 2 - centre[0], (nr[1][1] + nr[1][3]) / 2 - centre[1]))
        self.assertNotEqual(by_centre[0], "1")

    def test_fails(self):
        body = (-0.5, -0.5, 0.5, 0.5)
        two = [("1", (-1.3, -0.3, -0.7, 0.3)), ("2", (0.7, -0.3, 1.3, 0.3))]
        self.assertFalse(next_to_pin1((0.0, -1.0), body, two, "1"))   # as near to pin 2: marks neither
        self.assertFalse(next_to_pin1((-0.4, 0.0), body, two, "1"))   # inside the body
        self.assertFalse(next_to_pin1((1.5, 0.0), body, two, "1"))    # at pin 2
        self.assertTrue(next_to_pin1((-1.5, 0.0), body, two, "1"))

    def test_mark_takes_the_side_that_grows_the_courtyard_least(self):
        # a 1 x 2.5 mm two-row part (TI DQA0010A-like): pin 1 top-left. Left of pin 1 the mark widens the
        # 3.09 mm long side; above it, the 1.99 mm short side: above costs less courtyard area
        body = (-0.5, -1.25, 0.5, 1.25)
        pads = [{"number": str(i + 1), "type": "smd", "at": [x, -1.0 + 0.5 * k], "size": [0.6, 0.25]}
                for i, (x, k) in enumerate([(-0.45, k) for k in range(5)] + [(0.45, 4 - k) for k in range(5)])]
        crt = (-1.0, -1.55, 1.0, 1.55)
        pts = kigen.pin1_triangle(pads, body, "1", crt)
        self.assertIsNotNone(pts)
        self.assertLess(max(p[1] for p in pts), body[1])           # above the body
        self.assertGreaterEqual(min(p[0] for p in pts), crt[0])    # the long side is not widened

    def test_chamfer_corner_follows_pin1(self):
        body = (-2.0, -1.0, 2.0, 1.0)
        self.assertEqual(kigen.chamfer_corner(body, (-1.5, -0.5)), (-2.0, -1.0))
        self.assertEqual(kigen.chamfer_corner(body, (1.5, -0.5)), (2.0, -1.0))
        self.assertEqual(kigen.chamfer_corner(body, (1.5, 0.5)), (2.0, 1.0))
        self.assertEqual(kigen.chamfer_corner(body, (-1.5, 0.5)), (-2.0, 1.0))
        # pin 1 in the middle of a side: the corner at the top (or left) end of that side
        self.assertEqual(kigen.chamfer_corner(body, (0.0, 0.9)), (-2.0, 1.0))
        self.assertEqual(kigen.chamfer_corner(body, (1.9, 0.0)), (2.0, -1.0))
        self.assertEqual(kigen.chamfer_corner(body, None), (-2.0, -1.0))

    def test_one_land_has_no_mark(self):
        pads = [{"number": "1", "type": "smd", "at": [0.0, 0.0], "size": [7.0, 2.7]}]
        self.assertIsNone(kigen.pin1_triangle(pads, (-3.9, -1.2, 3.9, 1.2), "1", (-4.3, -1.6, 4.15, 1.6)))

    def test_pads_on_one_land(self):
        lands = [("A1", (-3.3, -0.6, -2.7, 0.6)), ("B12", (-3.3, -0.6, -2.7, 0.6)), ("A4", (-2.5, -0.6, -1.9, 0.6))]
        self.assertTrue(next_to_pin1((-3.0, -0.9), (-4.5, 0.5, 4.5, 7.5), lands, "A1"))


class EnclosedPin1(unittest.TestCase):
    """CRAFT-13 on a land whose pin 1 is enclosed by another land (a top-port microphone's signal pads inside
    its ground bars): no mark can be next to pin 1 by the rule, so the footprint carries Craft_Exempt; a pin 1
    on the edge carries none."""
    def part(self, enclosed):
        bars = [{"number": "3", "type": "smd", "shape": "rect", "at": a, "size": s}
                for a, s in (([0, -1.725], [1.3, 0.35]), ([0, 1.725], [1.3, 0.35]),
                             ([-1.225, 0], [0.35, 2.3]), ([1.225, 0], [0.35, 2.3]))]
        sig = [{"number": "1", "type": "smd", "shape": "rect", "at": [0.425, 0.675], "size": [0.4, 0.95]},
               {"number": "2", "type": "smd", "shape": "rect", "at": [-0.425, 0.675], "size": [0.4, 0.95]}]
        return {"part": {"mpn": "FIXTURE", "library": "Fixture"}, "pins": [{"number": "1"}],
                "footprint": {"name": "Fixture", "body": {"x": 3.0, "y": 4.0, "z": 1.0},
                              "pads": sig + (bars if enclosed else [])}}

    def exemption(self, enclosed):
        props = [p for p in find(parse(kigen.footprint(self.part(enclosed))[0]), "property") if p[1] == "Craft_Exempt"]
        return props[0][2] if props else ""

    def test_enclosed_pin1_is_exempt(self):
        self.assertTrue(self.exemption(True).startswith("CRAFT-13: pin 1's land is enclosed by pads 3"))

    def test_edge_pin1_is_not_exempt(self):
        self.assertEqual(self.exemption(False), "")


@unittest.skipUnless(kicadcli.cli(), "kicad-cli not found")
class CustomPads(unittest.TestCase):
    """The ring and ring-sector pads (custom_pads.py) on an inline fixture: radii, gaps, no copper
    in the port, and a ring that cannot hold its anchor is refused."""
    FIXTURE = {"part": {"mpn": "FIXTURE", "library": "Fixture"}, "pins": [{"number": "1"}],
               "footprint": {"name": "Fixture", "body": {"x": 3.0, "y": 3.0, "z": 1.0},
                             "pads": [{"number": "", "type": "np_thru_hole", "shape": "circle",
                                       "at": [0.0, 0.0], "size": [0.8, 0.8], "drill": 0.8}],
                             "rings": [{"number": "1", "center": [0.0, 0.0], "inner": 0.58,
                                        "outer": 1.04, "anchor": 0.4}],
                             "paste_sectors": [{"center": [0.0, 0.0], "inner": 0.6, "outer": 1.0,
                                                "count": 6, "gap": 0.12, "first_gap": 0.0}]}}

    def pads(self):
        text, _ = kigen.footprint(self.FIXTURE)
        path = os.path.join(tempfile.mkdtemp(), "f.kicad_mod")
        with open(path, "w") as fh:
            fh.write(text)
        return read_fp(path)[1]

    def test_ring(self):
        ring = [p for p in self.pads() if p["number"] == "1"][0]
        self.assertEqual(ring["shape"], "custom")
        self.assertNotIn("F.Paste", ring["layers"])
        (cx, cy), ri, ro = ring["rings"][0]
        self.assertAlmostEqual(ri, 0.58, places=4)
        self.assertAlmostEqual(ro, 1.04, places=4)
        self.assertAlmostEqual(math.hypot(cx, cy), 0.0, places=4)
        a = ring["size"][0] / 2  # the anchor stays on the ring, clear of the port
        self.assertGreaterEqual(math.hypot(*ring["at"]) - a, ri - EPS)
        self.assertLessEqual(math.hypot(*ring["at"]) + a, ro + EPS)
        self.assertEqual(rect_of(ring), (-1.04, -1.04, 1.04, 1.04))

    def test_sectors(self):
        secs = [p for p in self.pads() if p["layers"] == ["F.Paste"]]
        self.assertEqual(len(secs), 6)
        text, _ = kigen.footprint(self.FIXTURE)
        polys = [n for n in find(parse(text), "pad") if one(one(n, "primitives") or [], "gr_poly")]
        self.assertEqual(len(polys), 6)
        for n in polys:
            at = one(n, "at")
            x0, y0 = float(at[1]), float(at[2])
            pts = [(x0 + float(q[1]), y0 + float(q[2])) for q in find(one(one(one(n, "primitives"), "gr_poly"), "pts"), "xy")]
            for x, y in pts:
                self.assertTrue(0.6 - EPS <= math.hypot(x, y) <= 1.0 + EPS)
            # the two straight edges (outer arc end to inner arc start, inner end to outer start)
            # each sit gap/2 = 0.06 from a gap centre line at a multiple of 60 degrees
            k = len(pts) // 2
            for a, b in ((pts[k - 1], pts[k]), (pts[-1], pts[0])):
                ang = math.atan2(a[1] + b[1], a[0] + b[0])
                line = round(ang / (math.pi / 3)) * math.pi / 3
                for x, y in (a, b):
                    self.assertAlmostEqual(abs(-math.sin(line) * x + math.cos(line) * y), 0.06, delta=2e-4)

    def test_bad_ring(self):
        bad = {"rings": [{"number": "1", "center": [0, 0], "inner": 0.58, "outer": 1.04, "anchor": 0.6}]}
        with self.assertRaises(ValueError):
            kigen.custom_pads.ring_pads(bad)
        with self.assertRaises(ValueError):
            kigen.custom_pads.ring_pads({"rings": [{"number": "1", "center": [0, 0], "inner": 1.0, "outer": 0.5}]})


class PolyPads(unittest.TestCase):
    """The polygon pads (custom_pads.poly_pads) on an inline fixture: an L-shaped NSMD land, and a
    solder-mask-defined land as a copper-only pad plus a mask-and-paste aperture with the same
    number; bad outlines and anchors are refused."""
    L = [[-0.25, -0.3], [0.0, -0.3], [0.0, 0.3], [-0.6, 0.3], [-0.6, 0.05], [-0.25, 0.05]]
    FIXTURE = {"part": {"mpn": "FIXTURE", "library": "Fixture"}, "pins": [{"number": "1"}, {"number": "2"}],
               "footprint": {"name": "Fixture", "body": {"x": 3.0, "y": 3.0, "z": 1.0},
                             "polys": [{"number": "1", "layers": "smd", "anchor": [-0.6, -0.825],
                                        "points": [[x - 0.3, y - 1.0] for x, y in L]},
                                       {"number": "2", "layers": "copper", "anchor": [0.0, 0.9],
                                        "points": [[-0.5, 0.7], [0.5, 0.7], [0.5, 1.3], [-0.5, 1.3]]},
                                       {"number": "2", "layers": "aperture", "anchor": [0.0, 0.9],
                                        "points": [[-0.45, 0.75], [0.45, 0.75], [0.45, 1.25], [0.15, 1.25],
                                                   [0.15, 1.1], [-0.15, 1.1], [-0.15, 1.25], [-0.45, 1.25]]}]}}

    def pads(self):
        text, _ = kigen.footprint(self.FIXTURE)
        path = os.path.join(tempfile.mkdtemp(), "f.kicad_mod")
        with open(path, "w") as fh:
            fh.write(text)
        return read_fp(path)[1], parse(text)

    def outline(self, node):
        at = one(node, "at")
        x0, y0 = float(at[1]), float(at[2])
        return [(round(x0 + float(q[1]), 4), round(y0 + float(q[2]), 4))
                for q in find(one(one(one(node, "primitives"), "gr_poly"), "pts"), "xy")]

    def test_layers_and_outlines(self):
        pads, tree = self.pads()
        by = {(p["number"], tuple(p["layers"])): p for p in pads}
        self.assertEqual(sorted(by), [("1", ("F.Cu", "F.Mask", "F.Paste")), ("2", ("F.Cu",)),
                                      ("2", ("F.Mask", "F.Paste"))])
        nodes = {(n[1], tuple(str(x) for x in one(n, "layers")[1:])): n for n in find(tree, "pad")}
        self.assertEqual(self.outline(nodes[("1", ("F.Cu", "F.Mask", "F.Paste"))]),
                         [(round(x - 0.3, 4), round(y - 1.0, 4)) for x, y in self.L])
        cu, ap = nodes[("2", ("F.Cu",))], nodes[("2", ("F.Mask", "F.Paste"))]
        self.assertEqual(rect_of(by[("2", ("F.Cu",))]), (-0.5, 0.7, 0.5, 1.3))
        # the aperture is the drawn opening: no board-default mask expansion
        self.assertEqual(float(one(ap, "solder_mask_margin")[1]), 0.0)
        self.assertIsNone(one(cu, "solder_mask_margin"))
        # every aperture vertex lies 0.05 inside the copper
        for x, y in self.outline(ap):
            self.assertTrue(-0.45 - EPS <= x <= 0.45 + EPS and 0.75 - EPS <= y <= 1.25 + EPS)
        # the land check: the copper-only pad is pin 2's land, the aperture is not a second one
        lands = [p for p in pads if is_copper_pad(p)]
        self.assertEqual(sorted(p["number"] for p in lands), ["1", "2"])

    def test_bad_polys(self):
        poly = kigen.custom_pads.poly_pads
        sq = [[0, 0], [1, 0], [1, 1], [0, 1]]
        self.assertEqual(len(poly({"polys": [{"number": "1", "layers": "smd", "points": sq, "anchor": [0.5, 0.5]}]})), 1)
        for bad in ({"number": "1", "layers": "smd", "points": sq, "anchor": [1.5, 0.5]},        # anchor outside
                    {"number": "1", "layers": "smd", "points": sq, "anchor": [0.05, 0.5]},       # anchor over the edge
                    {"number": "1", "layers": "smd", "points": sq[:2], "anchor": [0.5, 0.5]},    # not a polygon
                    {"number": "1", "layers": "smd", "points": [[0, 0], [1, 0], [2, 0]], "anchor": [0.5, 0]},  # no area
                    {"number": "1", "layers": "smd", "points": [[0, 0], [1, 1], [1, 0], [0, 1]], "anchor": [0.5, 0.2]},  # crossed
                    {"number": "1", "layers": "paste", "points": sq, "anchor": [0.5, 0.5]}):     # unknown layer set
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                poly({"polys": [bad]})


class BackPads(unittest.TestCase):
    """`side = "back"` on an SMD pad (an edge-mount connector straddling the board: its centre pin and two ground legs
    on the front, two ground legs on the back): the pad is drawn on B.Cu, B.Mask and B.Paste, counts as a land, and
    a side other than front or back is refused."""
    FIXTURE = {"part": {"mpn": "FIXTURE", "library": "Fixture"}, "pins": [{"number": "1"}, {"number": "2"}],
               "footprint": {"name": "Fixture", "body": {"x": 7.0, "y": 4.8, "z": 1.0}, "mating_side": "top",
                             "pads": [{"number": "1", "at": [0.0, 0.3], "size": [1.27, 3.6]},
                                      {"number": "2", "at": [-2.825, 0.0], "size": [1.35, 4.2]},
                                      {"number": "2", "at": [2.825, 0.0], "size": [1.35, 4.2]},
                                      {"number": "2", "at": [-2.825, 0.0], "size": [1.35, 4.2], "side": "back"},
                                      {"number": "2", "at": [2.825, 0.0], "size": [1.35, 4.2], "side": "back"}]}}

    def pads(self, fixture):
        text, _ = kigen.footprint(fixture)
        path = os.path.join(tempfile.mkdtemp(), "f.kicad_mod")
        with open(path, "w") as fh:
            fh.write(text)
        return read_fp(path)[1]

    def test_layers(self):
        pads = self.pads(self.FIXTURE)
        layers = sorted((p["number"], tuple(p["layers"])) for p in pads)
        self.assertEqual(layers, [("1", ("F.Cu", "F.Mask", "F.Paste"))]
                         + [("2", ("B.Cu", "B.Mask", "B.Paste"))] * 2 + [("2", ("F.Cu", "F.Mask", "F.Paste"))] * 2)
        self.assertEqual(len([p for p in pads if is_copper_pad(p)]), 5)

    def test_no_paste(self):
        import copy
        f = copy.deepcopy(self.FIXTURE)
        f["footprint"]["pads"][3]["paste"] = False
        self.assertIn(("2", ("B.Cu", "B.Mask")), [(p["number"], tuple(p["layers"])) for p in self.pads(f)])

    def test_bad_side(self):
        import copy
        for bad in ("bottom", "top", ""):
            f = copy.deepcopy(self.FIXTURE)
            f["footprint"]["pads"][3]["side"] = bad
            with self.subTest(side=bad), self.assertRaises(ValueError):
                kigen.footprint(f)
        f = copy.deepcopy(self.FIXTURE)
        f["footprint"]["pads"][3]["type"] = "thru_hole"
        f["footprint"]["pads"][3]["drill"] = 0.5
        with self.assertRaises(ValueError):                              # only an SMD pad has a side
            kigen.footprint(f)


if __name__ == "__main__":
    unittest.main()
