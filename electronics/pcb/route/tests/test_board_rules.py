"""The board's own rules reach the router (boardrules.py, dsn.rewrite): the .kicad_pro net classes and board
minimums, the .kicad_dru constraints KiCad's DRC applies to a track, and the copper-to-outline clearance.

Run from electronics/pcb/route: python3 -m unittest discover tests
"""

# SPDX-FileCopyrightText: 2026 The OpenDAP Project
# SPDX-License-Identifier: GPL-3.0-or-later

import os
import shutil
import sys
import tempfile
import tomllib
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import boardrules as br  # noqa: E402
import dsn  # noqa: E402
import routeprofile as prof  # noqa: E402
import specctra  # noqa: E402

FX = os.path.join(HERE, "fixtures")


def board_dir(with_pro=True, with_dru=True):
    d = tempfile.mkdtemp(prefix="route-rules-")
    for ext, want in ((".kicad_pro", with_pro), (".kicad_dru", with_dru)):
        if want:
            shutil.copy(os.path.join(FX, "tiny" + ext), os.path.join(d, "tiny" + ext))
    open(os.path.join(d, "tiny.kicad_pcb"), "w").close()
    return d, os.path.join(d, "tiny.kicad_pcb")


def dsn_text():
    with open(os.path.join(FX, "tiny.dsn")) as fh:
        return fh.read()


def profile():
    with open(os.path.join(FX, "tiny.toml"), "rb") as fh:
        return tomllib.load(fh)


class Load(unittest.TestCase):
    def setUp(self):
        self.d, self.board = board_dir()
        self.addCleanup(shutil.rmtree, self.d)

    def test_board_minimums_and_classes(self):
        r = br.load(self.board)
        self.assertEqual((r["min_track_width_mm"], r["min_clearance_mm"], r["edge_clearance_mm"]), (0.09, 0.08, 0.3))
        self.assertEqual(r["class_clearance_mm"]["DDR_50SE"], 0.31)
        self.assertNotIn("ZONE_CORE", r["class_clearance_mm"])

    def test_the_header_reports_the_floor_the_dru_rules_set(self):
        # the .kicad_pro says 0.09 / 0.08 mm; the .kicad_dru's "track minimum" raises the width to 0.1 mm, so the
        # header reports what a Default track routes at, not the project file's minimums
        line = br.summary(br.load(self.board))
        self.assertIn(">= 0.1 mm wide", line)
        self.assertIn("copper to edge 0.3 mm", line)
        self.assertIn("7 .kicad_dru rules, 1 not read", line)

    def test_a_missing_project_file_is_refused(self):
        os.remove(os.path.join(self.d, "tiny.kicad_pro"))
        with self.assertRaisesRegex(br.BoardRulesError, "kicad_pro"):
            br.load(self.board)

    def test_no_dru_gives_the_project_rules_only(self):
        os.remove(os.path.join(self.d, "tiny.kicad_dru"))
        r = br.load(self.board)
        self.assertEqual(r["rules"], [])
        self.assertEqual(br.floor(r, ["DDR_50SE"], "In2.Cu"), (0.09, 0.31))

    def test_rules_the_evaluator_cannot_read_are_listed(self):
        self.assertEqual(br.load(self.board)["skipped"],
                         [{"rule": "pair gap", "condition": "A.inDiffPair('*') && B.NetName == 'X'"}])

    def test_a_rule_with_no_routing_constraint_is_not_the_routers(self):
        with open(os.path.join(self.d, "tiny.kicad_dru"), "a") as fh:
            fh.write("(rule \"rework\" (condition \"A.getField('Rework') == 'BGA'\")"
                     " (constraint courtyard_clearance (min 2mm)))\n")
        self.assertEqual([u["rule"] for u in br.load(self.board)["skipped"]], ["pair gap"])

    def test_an_unread_rule_stops_the_route_until_reviewed(self):
        r = br.load(self.board)
        (err,) = br.unread_errors(r, {})
        self.assertIn("pair gap", err)
        self.assertIn("inDiffPair", err)
        self.assertEqual(br.unread_errors(r, {"pair gap": "the router keeps pairs apart by class"}), [])
        self.assertIn("remove it", br.unread_errors(r, {"pair gap": "x", "gone": "y"})[0])

    def test_the_profile_allow_list_needs_a_reason(self):
        p = profile()
        p["unread_rule"] = [{"rule": "pair gap", "reason": " "}]
        with self.assertRaisesRegex(prof.ProfileError, "unread_rule"):
            prof.check(p)


class Floor(unittest.TestCase):
    def setUp(self):
        self.d, self.board = board_dir()
        self.addCleanup(shutil.rmtree, self.d)
        self.r = br.load(self.board)

    def test_the_last_matching_rule_wins_per_layer(self):
        self.assertEqual(br.floor(self.r, ["DDR_50SE", "ZONE_CORE", "Default"], "In2.Cu")[0], 0.1)
        self.assertEqual(br.floor(self.r, ["DDR_50SE", "ZONE_CORE", "Default"], "B.Cu")[0], 0.18)
        self.assertEqual(br.floor(self.r, ["Default"], "B.Cu")[0], 0.1)

    def test_an_area_only_rule_does_not_set_the_floor(self):
        # "escape neck" applies inside BGA_ESCAPE only: outside it the 0.1 mm minimum stands
        self.assertEqual(br.floor(self.r, ["Default"], "F.Cu")[0], 0.1)

    def test_clearance_from_the_class_then_the_dru(self):
        self.assertEqual(br.floor(self.r, ["Default"], "F.Cu")[1], 0.15)
        self.assertEqual(br.floor(self.r, ["PWR_VSYS", "Default"], "F.Cu")[1], 0.2)

    def test_condition_language(self):
        ev = br.evaluate
        ctx = {"A": br.track(["USB3_90D"], "In2.Cu", "/USB_TX_P")}
        self.assertTrue(ev("A.Type == 'Track' && (A.hasNetclass('USB2_90D') || A.hasNetclass('USB3_90D'))", ctx))
        self.assertTrue(ev("A.NetClass == '*_9?D' && A.Layer != 'F.Cu'", ctx))
        self.assertFalse(ev("A.Type == 'Via' || A.memberOfFootprint('H*')", ctx))
        self.assertTrue(ev("A.isCoupledDiffPair() && !A.intersectsArea('BGA_ESCAPE')", ctx))
        with self.assertRaises(br.Unsupported):
            ev("A.inDiffPair('*')", ctx)
        with self.assertRaises(br.Unsupported):
            ev("B.NetName != 'GND'", ctx)
        pad = dict(br.track(["Default"], "In2.Cu"), Type="Pad")
        self.assertTrue(ev("(A.Type == 'Pad' || B.Type == 'Pad') && A.Parent != B.Parent", dict(ctx, B=pad)))

    def test_a_rule_between_two_items_sets_the_floor_of_either(self):
        # spacing of a class to any other signal net, written for either side (PCB-S-24's form)
        self.r["rules"].append({"name": "ddr spacing", "layer": "inner", "constraints": {"clearance": 0.3075},
                                "condition": "((A.hasNetclass('DDR_*') && B.NetName != 'GND') || "
                                             "(B.hasNetclass('DDR_*') && A.NetName != 'GND'))"})
        self.r["rules"].append({"name": "pad spacing", "layer": None, "constraints": {"clearance": 0.13},
                                "condition": "(A.Type == 'Pad' || B.Type == 'Pad') && A.Parent != B.Parent"})
        self.assertEqual(br.floor(self.r, ["DDR_50SE"], "In2.Cu")[1], 0.3075)
        self.assertEqual(br.floor(self.r, ["DDR_50SE"], "B.Cu")[1], 0.31)
        self.assertEqual(br.floor(self.r, ["Default"], "F.Cu")[1], 0.15)


class Rewrite(unittest.TestCase):
    def setUp(self):
        self.d, self.board = board_dir()
        self.addCleanup(shutil.rmtree, self.d)
        self.r = br.load(self.board)

    def rewritten(self, p=None):
        t = specctra.parse(dsn_text())
        dsn.rewrite(t, p or profile(), rules=self.r)
        return t

    def test_the_default_class_routes_at_the_board_floor(self):
        net = specctra.kid(self.rewritten(), "network")
        dflt = [c for c in specctra.kids(net, "class") if c[1] == "kicad_default"][0]
        self.assertEqual(specctra.kid(dflt, "rule"), ["rule", ["width", "100"], ["clearance", "150"]])
        s = specctra.kid(self.rewritten(), "structure")
        self.assertEqual(specctra.kid(s, "rule"), ["rule", ["width", "100"], ["clearance", "150"]])

    def test_a_profile_class_under_the_floor_is_refused(self):
        p = profile()
        p["class"][0]["width_mm"]["B.Cu"] = 0.15
        with self.assertRaisesRegex(prof.ProfileError, r"DDR_50SE.*B\.Cu.*0\.15.*0\.18"):
            self.rewritten(p)

    def test_a_profile_class_clearance_rises_to_the_floor(self):
        p = profile()
        p["class"][0]["clearance_mm"] = 0.2
        net = specctra.kid(self.rewritten(p), "network")
        ddr = [c for c in specctra.kids(net, "class") if c[1].startswith("DDR_50SE")][0]
        self.assertEqual(specctra.kid(ddr, "rule"), ["rule", ["width", "188"], ["clearance", "310"]])

    def test_the_outline_gets_a_keepout_band_on_every_signal_layer(self):
        s = specctra.kid(self.rewritten(), "structure")
        band = [k for k in specctra.kids(s, "keepout") if k[1] == "edge"]
        self.assertEqual(sorted({k[2][1] for k in band}), ["B.Cu", "F.Cu", "In2.Cu"])
        self.assertEqual(len(band), 4 * 3)        # four outline edges, three signal layers
        # the first edge (KiCad y 0) gets a band 0.3 mm to each side of it
        ys = [float(v) for v in band[0][2][4::2]]
        self.assertAlmostEqual(min(ys), -300.0)

    def test_a_profile_class_the_project_does_not_name_is_refused(self):
        p = profile()
        p["class"][0]["name"] = "DDR_51SE"
        with self.assertRaisesRegex(prof.ProfileError, "DDR_51SE matches no net class"):
            self.rewritten(p)

    def test_nets_per_class(self):
        t = specctra.parse(dsn_text())
        self.assertEqual(dsn.class_counts(t, profile()), {"DDR_50SE": 1, "[default]": 2})

    def test_a_board_whose_classes_did_not_reach_the_dsn_is_refused(self):
        t = specctra.parse(dsn_text())
        net = specctra.kid(t, "network")
        for c in specctra.kids(net, "class"):
            c[1] = "kicad_default"
        with self.assertRaisesRegex(prof.ProfileError, "net classes"):
            dsn.rewrite(t, profile(), rules=self.r)


if __name__ == "__main__":
    unittest.main()
