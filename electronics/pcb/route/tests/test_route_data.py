"""Fixture tests of the route engine's pure-Python parts: DSN parse and rewrite, SES to route data, lengths.

Run from electronics/pcb/route: python3 -m unittest discover tests
"""

# SPDX-FileCopyrightText: 2026 The OpenDAP Project
# SPDX-License-Identifier: GPL-3.0-or-later

import copy
import os
import sys
import tomllib
import unittest

for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import dsn  # noqa: E402
import lengths  # noqa: E402
import routeprofile as prof  # noqa: E402
import ses  # noqa: E402
import specctra  # noqa: E402

FX = os.path.join(HERE, "fixtures")


def load(name):
    with open(os.path.join(FX, name)) as fh:
        return fh.read()


def profile():
    with open(os.path.join(FX, "tiny.toml"), "rb") as fh:
        return tomllib.load(fh)


class Specctra(unittest.TestCase):
    def test_parse_keeps_the_string_quote_and_quoted_tokens(self):
        t = specctra.parse(load("tiny.dsn"))
        self.assertEqual(specctra.kid(specctra.kid(t, "parser"), "string_quote"), ["string_quote", '"'])
        net = specctra.kids(specctra.kid(t, "network"), "net")[0]
        self.assertEqual(net[1], "/DDR DQ0")
        self.assertIsInstance(net[1], specctra.Quoted)

    def test_dump_round_trips(self):
        t = specctra.parse(load("tiny.dsn"))
        self.assertEqual(specctra.parse(specctra.dump(t)), t)

    def test_unbalanced_input_is_refused(self):
        with self.assertRaises(ValueError):
            specctra.parse("(pcb (a)")
        with self.assertRaises(ValueError):
            specctra.parse('(pcb "x)')


class Profile(unittest.TestCase):
    def test_fixture_is_valid(self):
        prof.check(profile())

    def test_unknown_via_in_a_class_is_refused(self):
        p = profile()
        p["class"][0]["vias"] = ["nope"]
        with self.assertRaisesRegex(prof.ProfileError, "unknown via"):
            prof.check(p)

    def test_class_layer_must_be_a_signal_layer(self):
        p = profile()
        p["class"][0]["layers"] = ["In1.Cu"]
        with self.assertRaisesRegex(prof.ProfileError, "not a signal layer"):
            prof.check(p)

    def test_neck_allowance_is_a_width_under_the_class(self):
        p = profile()
        p["class"][0]["neck_mm"] = 0.5
        with self.assertRaisesRegex(prof.ProfileError, "neck_mm"):
            prof.check(p)

    def test_widths(self):
        p = profile()
        c = prof.class_map(p)["DDR_50SE"]
        self.assertEqual(prof.width_on(p, c, "In2.Cu"), 0.1025)
        self.assertEqual(prof.route_width(p, c), 0.188)
        self.assertEqual(prof.width_on(p, None, "F.Cu"), 0.1)

    def test_stage_membership(self):
        p = profile()
        self.assertTrue(prof.in_stage(prof.stage(p, "ddr"), "/DDR DQ0", "DDR_50SE"))
        self.assertFalse(prof.in_stage(prof.stage(p, "rest"), "/DDR DQ0", "DDR_50SE"))
        self.assertTrue(prof.in_stage(prof.stage(p, "rest"), "SIG", None))


class Rewrite(unittest.TestCase):
    def rewritten(self, stage=None, wiring=None, p=None):
        t = specctra.parse(load("tiny.dsn"))
        dsn.rewrite(t, p or profile(), stage, wiring)
        return specctra.parse(specctra.dump(t))

    def test_a_clearance_per_layer_is_a_layer_rule_over_the_least(self):
        p = profile()
        p["class"][0]["clearance_mm"] = {"In2.Cu": 0.31, "B.Cu": 0.1}
        net = specctra.kid(self.rewritten(p=p), "network")
        ddr = [c for c in specctra.kids(net, "class") if c[1].startswith("DDR_50SE")][0]
        self.assertEqual(specctra.kid(ddr, "rule")[2], ["clearance", "100"])
        self.assertEqual(specctra.kids(ddr, "layer_rule"), [["layer_rule", "In2.Cu", ["rule", ["clearance", "310"]]]])

    def test_a_clearance_table_names_copper_layers(self):
        p = profile()
        p["class"][0]["clearance_mm"] = {"In9.Cu": 0.31}
        with self.assertRaisesRegex(prof.ProfileError, "clearance_mm"):
            prof.check(p)

    def test_non_signal_layers_become_power(self):
        s = specctra.kid(self.rewritten(), "structure")
        types = {L[1]: specctra.kid(L, "type")[1] for L in specctra.kids(s, "layer")}
        self.assertEqual(types, {"F.Cu": "signal", "In1.Cu": "power", "In2.Cu": "signal", "B.Cu": "signal"})

    def test_vias_padstacks_and_rules(self):
        t = self.rewritten()
        s = specctra.kid(t, "structure")
        self.assertEqual(specctra.kid(s, "via")[1:], ["through", "f-in2"])
        pads = {k[1]: k for k in specctra.kids(specctra.kid(t, "library"), "padstack")}
        self.assertNotIn("Via[0-3]_600:300_um", pads)
        self.assertEqual([sh[1][1] for sh in specctra.kids(pads["f-in2"], "shape")], ["F.Cu", "In1.Cu", "In2.Cu"])
        self.assertEqual(specctra.kid(s, "rule"), ["rule", ["width", "100"], ["clearance", "100"]])

    def test_class_gets_its_layers_widest_width_and_clearance(self):
        net = specctra.kid(self.rewritten(), "network")
        ddr = [c for c in specctra.kids(net, "class") if c[1].startswith("DDR_50SE")][0]
        self.assertEqual(specctra.kid(ddr, "circuit"),
                         ["circuit", ["use_via", "f-in2", "through"], ["use_layer", "In2.Cu", "B.Cu"]])
        self.assertEqual(specctra.kid(ddr, "rule"), ["rule", ["width", "188"], ["clearance", "310"]])

    def test_plane_and_keepout_use_dsn_coordinates(self):
        s = specctra.kid(self.rewritten(), "structure")
        plane = specctra.kid(s, "plane")
        self.assertEqual(plane[1], "GND")
        self.assertEqual(plane[2][:5], ["polygon", "In1.Cu", "0", "0", "0"])
        keep = specctra.kid(s, "keepout")
        self.assertEqual(keep[2][:5], ["polygon", "In2.Cu", "0", "1000", "-1000"])

    def test_board_keepouts_go_and_unplaned_power_layers_get_a_wire_keepout(self):
        t = specctra.parse(load("tiny.dsn"))
        specctra.kid(t, "structure").append(["keepout", "", ["polygon", "F.Cu", "0", "0", "0", "1", "1"]])
        dsn.rewrite(t, profile())
        s = specctra.kid(t, "structure")
        self.assertEqual([k[2][1] for k in specctra.kids(s, "keepout")], ["In2.Cu"])
        self.assertEqual([k[2][1] for k in specctra.kids(s, "wire_keepout")], [])
        p = profile()
        p["plane"] = []
        t = specctra.parse(load("tiny.dsn"))
        dsn.rewrite(t, p)
        self.assertEqual([k[2][1] for k in specctra.kids(specctra.kid(t, "structure"), "wire_keepout")], ["In1.Cu"])
        # A plane the board's own zones export counts too.
        t = specctra.parse(load("tiny.dsn"))
        specctra.kid(t, "structure").append(["plane", "GND", ["polygon", "In1.Cu", "0", "0", "0", "1", "1"]])
        dsn.rewrite(t, p)
        self.assertEqual(specctra.kids(specctra.kid(t, "structure"), "wire_keepout"), [])

    def test_stage_keeps_its_nets_and_the_plane_nets(self):
        net = specctra.kid(self.rewritten("ddr"), "network")
        self.assertEqual(sorted(n[1] for n in specctra.kids(net, "net")), ["/DDR DQ0", "GND"])

    def test_a_stage_without_planes_leaves_the_plane_nets_out(self):
        p = profile()
        next(s for s in p["stage"] if s["name"] == "ddr")["planes"] = False
        net = specctra.kid(self.rewritten("ddr", p=p), "network")
        self.assertEqual(sorted(n[1] for n in specctra.kids(net, "net")), ["/DDR DQ0"])

    def test_earlier_copper_is_protected_wiring(self):
        wiring = {"tracks": [{"net": "/DDR DQ0", "layer": "F.Cu", "width_mm": 0.1, "points": [[1, 2], [3, 2]]}],
                  "vias": [{"net": "/DDR DQ0", "via": "through", "at": [3, 2]}]}
        w = specctra.kid(self.rewritten("ddr", wiring), "wiring")
        wire, via = specctra.kid(w, "wire"), specctra.kid(w, "via")
        self.assertEqual(specctra.kid(wire, "path"), ["path", "F.Cu", "100", "1000", "-2000", "3000", "-2000"])
        self.assertEqual(specctra.kid(wire, "type"), ["type", "protect"])
        self.assertEqual(via[:4], ["via", "through", "3000", "-2000"])

    def test_earlier_copper_of_a_net_outside_the_stage_is_a_keepout(self):
        # Freerouting drops a wire or via whose net is not in the network ("net not found"), and files net-less
        # wiring under the plane net: copper of a net the stage leaves out becomes keep-outs on its layers (a
        # track segment a polygon around it, a via a circle on each layer of its span); the stage's own nets keep
        # their wiring.
        wiring = {"tracks": [{"net": "SIG", "layer": "F.Cu", "width_mm": 0.2, "points": [[1, 2], [3, 2]]},
                             {"net": "/DDR DQ0", "layer": "F.Cu", "width_mm": 0.1, "points": [[1, 3], [3, 3]]}],
                  "vias": [{"net": "SIG", "via": "f-in2", "at": [3, 2]},
                           {"net": "/DDR DQ0", "via": "through", "at": [3, 3]}]}
        t = self.rewritten("ddr", wiring)
        w = specctra.kid(t, "wiring")
        self.assertEqual([specctra.kid(x, "net") for x in specctra.kids(w, "wire") + specctra.kids(w, "via")],
                         [["net", "/DDR DQ0"], ["net", "/DDR DQ0"]])
        ko = [specctra.parse(specctra.dump(k)) for k in specctra.kids(specctra.kid(t, "structure"), "keepout")]
        circles = [k[2] for k in ko if k[2][0] == "circle"]
        self.assertEqual(sorted(c[1] for c in circles), ["F.Cu", "In1.Cu", "In2.Cu"])
        self.assertTrue(all(c[2:] == ["275", "3000", "-2000"] for c in circles))
        polys = [k[2] for k in ko if k[2][0] == "polygon" and k[2][1] == "F.Cu"]
        segs = [q for q in polys if all(800 <= float(x) <= 3200 for x in q[3::2])
                and all(1800 <= -float(y) <= 2200 for y in q[4::2])]
        self.assertEqual(len(segs), 1)
        xs, ys = [float(x) for x in segs[0][3::2]], [-float(y) for y in segs[0][4::2]]
        self.assertLessEqual(min(xs), 900.0)
        self.assertGreaterEqual(max(xs), 3100.0)
        self.assertLessEqual(min(ys), 1900.0)
        self.assertGreaterEqual(max(ys), 2100.0)

    def test_earlier_zones_are_planes_of_their_nets(self):
        wiring = {"tracks": [], "vias": [], "zones": [
            {"net": "SIG", "layer": "In2.Cu", "polygon_mm": [[1, 1], [2, 1], [2, 2]]}]}
        t = self.rewritten("ddr", wiring)
        planes = specctra.kids(specctra.kid(t, "structure"), "plane")
        self.assertIn(["plane", "SIG", ["polygon", "In2.Cu", "0", "1000", "-1000", "2000", "-1000", "2000",
                                         "-2000"]], [specctra.parse(specctra.dump(x)) for x in planes])

    def test_wrong_layer_stack_is_refused(self):
        p = profile()
        p["copper_layers"] = ["F.Cu", "B.Cu"]
        p["signal_layers"] = ["F.Cu", "B.Cu"]
        p["class"] = []
        p["plane"] = []
        p["keepout"] = []
        p["via"] = [p["via"][0]]
        with self.assertRaisesRegex(prof.ProfileError, "copper layers"):
            dsn.rewrite(specctra.parse(load("tiny.dsn")), p)

    def test_net_classes(self):
        t = specctra.parse(load("tiny.dsn"))
        self.assertEqual(dsn.net_classes(t, profile()), {"/DDR DQ0": "DDR_50SE", "GND": None, "SIG": None})


class PlaneIslands(unittest.TestCase):
    """A plane the board fills as a zone reaches the router as its islands (route.split_planes), so a connection
    between two islands is one the router must make (the flex's ground beside its FH12-6S, tools 90f46ee)."""

    def setUp(self):
        import route
        self.route = route

    def test_each_island_becomes_a_plane_of_its_net(self):
        planes = [{"net": "GND", "layers": ["In1.Cu", "In2.Cu"]}]
        isl = {"GND|In1.Cu": [[[0, 0], [9, 0], [9, 10], [0, 10]], [[11, 0], [20, 0], [20, 10], [11, 10]]]}
        out = self.route.split_planes(planes, isl)
        self.assertEqual([(q["layers"], q.get("polygon_mm", [None])[0]) for q in out],
                         [(["In1.Cu"], [0, 0]), (["In1.Cu"], [11, 0]), (["In2.Cu"], None)])

    def test_two_islands_are_two_planes_in_the_dsn(self):
        p = profile()
        isl = {"GND|In1.Cu": [[[0, 0], [9, 0], [9, 10], [0, 10]], [[11, 0], [20, 0], [20, 10], [11, 10]]]}
        p["plane"] = self.route.split_planes(p["plane"], isl)
        t = specctra.parse(load("tiny.dsn"))
        dsn.rewrite(t, p)
        planes = [q for q in specctra.kids(specctra.kid(t, "structure"), "plane") if q[1] == "GND"]
        self.assertEqual(len(planes), 2)

    def test_the_exported_zone_plane_gives_way_to_the_islands(self):
        # KiCad exports the board's GND zone as a plane over its outline; left in, it would join the islands again
        p = profile()
        isl = {"GND|In1.Cu": [[[0, 0], [9, 0], [9, 10], [0, 10]], [[11, 0], [20, 0], [20, 10], [11, 10]]]}
        p["plane"] = self.route.split_planes(p["plane"], isl)
        t = specctra.parse(load("tiny.dsn"))
        s = specctra.kid(t, "structure")
        for L in ("In1.Cu", "In2.Cu"):
            s.append(["plane", specctra.Quoted("GND"), ["polygon", L, "0"] + ["0", "0", "20000", "0", "20000", "-10000"]])
        dsn.rewrite(t, p)
        planes = [(q[2][1], len(q[2])) for q in specctra.kids(specctra.kid(t, "structure"), "plane") if q[1] == "GND"]
        self.assertEqual(sorted(planes), [("In1.Cu", 11), ("In1.Cu", 11), ("In2.Cu", 9)])


class Groups(unittest.TestCase):
    def test_groups_by_zone_classes_and_area_rules(self):
        import route
        t = specctra.parse(load("tiny.dsn"))
        p = profile()
        p["confine"] = {"prefix": "ZONE_", "corridor": "ZONE_CORRIDOR", "shared": [], "free_nets": ["GND"]}
        p["area_rule"] = [{"area": "AUDIO_ANALOG", "allowed_classes": ["DDR_50SE"], "kind": "wire_keepout"}]
        g = route.net_groups(t, p, None)
        self.assertEqual(sorted(g), ["*|0", "ZONE_CORE"])
        self.assertEqual(g["ZONE_CORE"][1], ["/DDR DQ0"])
        self.assertEqual(g["ZONE_CORE"][0], {"allowed": ["ZONE_CORE"], "forbid": []})
        self.assertEqual(sorted(g["*|0"][1]), ["GND", "SIG"])
        self.assertEqual(g["*|0"][0]["forbid"][0]["kind"], "wire_keepout")


class Session(unittest.TestCase):
    def data(self):
        t = specctra.parse(load("tiny.dsn"))
        return ses.read(specctra.parse(load("tiny.ses")), profile(), dsn.net_classes(t, profile()))

    def test_tracks_in_kicad_mm_with_class_width_per_layer(self):
        d = self.data()
        self.assertEqual(d["schema"], "opendap.route/v1")
        t0 = d["tracks"][0]
        self.assertEqual((t0["net"], t0["layer"], t0["width_mm"]), ("/DDR DQ0", "B.Cu", 0.188))
        self.assertEqual(t0["points"], [[5.5, 5.0], [10.0, 5.0]])
        self.assertEqual(d["tracks"][1]["width_mm"], 0.1025)
        self.assertEqual(d["vias"], [{"net": "/DDR DQ0", "via": "f-in2", "at": [10.0, 5.0]}])

    def test_protected_copper_is_not_this_stages(self):
        s = load("tiny.ses").replace("(via \"f-in2\" 100000 -50000)", "(via \"f-in2\" 100000 -50000 (type protect))")
        end = "            145000 -50000\n          )\n"
        s = s.replace(end + "        )", end + "          (type fix)\n        )")
        t = specctra.parse(load("tiny.dsn"))
        d = ses.read(specctra.parse(s), profile(), dsn.net_classes(t, profile()))
        self.assertEqual(d["vias"], [])
        self.assertEqual(len(d["tracks"]), len(self.data()["tracks"]) - 1)

    def test_pour_class_tracks_carry_their_pour_width(self):
        p = profile()
        p["class"][0]["pour_width_mm"] = {"B.Cu": 1.5, "In2.Cu": 3.0}
        t = specctra.parse(load("tiny.dsn"))
        d = ses.read(specctra.parse(load("tiny.ses")), p, dsn.net_classes(t, p))
        self.assertEqual([x.get("pour_width_mm") for x in d["tracks"]], [1.5, 3.0, None])

    def classes(self, p):
        return dsn.net_classes(specctra.parse(load("tiny.dsn")), p)

    def necked(self, p=None):
        p = p or profile()
        s = load("tiny.ses").replace("(path B.Cu 1880", "(path B.Cu 1500")
        t = specctra.parse(load("tiny.dsn"))
        return ses.read(specctra.parse(s), p, dsn.net_classes(t, p))

    def test_a_narrower_session_width_is_kept_as_a_neck_down(self):
        t0 = self.necked()["tracks"][0]
        self.assertEqual((t0["width_mm"], t0["neck_from_mm"]), (0.15, 0.188))
        self.assertNotIn("neck_from_mm", self.data()["tracks"][0])

    def test_a_neck_down_needs_the_classs_allowance_and_the_boards_floor(self):
        p = profile()
        (err,) = ses.neck_errors(self.necked(p), p, lambda c, L: 0.1, self.classes(p))
        self.assertIn("DDR_50SE", err)
        self.assertIn("neck_mm", err)
        p["class"][0]["neck_mm"] = 0.15
        self.assertEqual(ses.neck_errors(self.necked(p), p, lambda c, L: 0.1, self.classes(p)), [])
        self.assertIn("0.16", ses.neck_errors(self.necked(p), p, lambda c, L: 0.16, self.classes(p))[0])
        p["class"][0]["neck_mm"] = 0.17
        self.assertTrue(ses.neck_errors(self.necked(p), p, lambda c, L: 0.1, self.classes(p)))

    def test_merge(self):
        d = self.data()
        m = ses.merge(d, copy.deepcopy(d))
        self.assertEqual(len(m["tracks"]), 2 * len(d["tracks"]))
        self.assertNotIn("zones", m)
        z = {"net": "GND", "layer": "In1.Cu", "polygon_mm": [[0, 0], [1, 0], [1, 1]]}
        self.assertEqual(ses.merge(d, {"zones": [z]})["zones"], [z])


class Lengths(unittest.TestCase):
    def test_per_net_length_delay_vias(self):
        t = specctra.parse(load("tiny.dsn"))
        d = ses.read(specctra.parse(load("tiny.ses")), profile(), dsn.net_classes(t, profile()))
        r = lengths.check_groups(d, profile())
        n = r["nets"]["/DDR DQ0"]
        self.assertEqual(n["length_mm"], 9.0)
        self.assertEqual(n["delay_ps"], 4.5 * 6 + 4.5 * 7)
        self.assertEqual(n["vias"], 1)
        self.assertEqual(r["nets"]["SIG"]["length_mm"], 14.0)
        self.assertEqual(r["groups"][0]["verdict"], "pass")

    def test_group_limits_fail(self):
        p = profile()
        p["match"] = [{"name": "g", "nets": ["*"], "max_skew_mm": 1.0, "max_vias": 0}]
        d = {"tracks": [{"net": "A", "layer": "F.Cu", "width_mm": 0.1, "points": [[0, 0], [10, 0]]},
                        {"net": "B", "layer": "F.Cu", "width_mm": 0.1, "points": [[0, 0], [12, 0]]}],
             "vias": [{"net": "A", "via": "through", "at": [0, 0]}]}
        g = lengths.check_groups(d, p)["groups"][0]
        self.assertEqual(g["verdict"], "fail")
        self.assertEqual(g["skew_mm"], 2.0)
        self.assertTrue(any("vias" in w for w in g["why"]))

    def test_skew_against_reference(self):
        p = profile()
        p["match"] = [{"name": "g", "nets": ["DQ*"], "reference": ["DQS*"], "max_skew_mm": 1.5}]
        d = {"tracks": [{"net": n, "layer": "F.Cu", "width_mm": 0.1, "points": [[0, 0], [L, 0]]}
                        for n, L in (("DQ0", 10), ("DQ1", 11), ("DQS0", 10.5))], "vias": []}
        g = lengths.check_groups(d, p)["groups"][0]
        self.assertEqual(g["skew_mm"], 0.5)
        self.assertEqual(g["verdict"], "pass")


if __name__ == "__main__":
    unittest.main()
