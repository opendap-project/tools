"""The fixture rows of TestBoard (testboard.py): each takes a rule name and draws a failing and a passing object
sized from the rule's own value, so the board follows the rules file. Split from testboard.py (HL-20).

KiCad's Python (3.9), with pcbnew.
"""

from __future__ import annotations

import pcbnew

DELTA = 0.01  # mm, testboard.DELTA: the margin between a rule's limit and the objects on either side of it


class FixtureRows:
    """Mixed into TestBoard: one method per rule kind, each adding one row."""

    @staticmethod
    def v(limit, fail, kind="min"):
        """A value just past the limit (fail) or just inside it (pass)."""
        if kind == "min":
            return limit - DELTA if fail else limit + DELTA
        return limit + DELTA if fail else limit - DELTA

    # Each takes the rule name and draws a failing and a passing object
    # sized from the rule's own value, so the board follows the rules file.

    def track_width(self, name, layer):
        """A track on layer just under (fail) and over (pass) the rule's track_width."""
        w = self.rule(name).value("track_width")

        def build(x, y, fail):
            self.track(x, y, x + 3, y, self.v(w, fail), layer)
        self._row(name, build, name)

    def track_clearance(self, name, layer, width):
        """Two parallel tracks of width on layer, their gap around the rule's clearance."""
        gap = self.rule(name).value("clearance")

        def build(x, y, fail):
            g = self.v(gap, fail)
            self.track(x, y, x + 3, y, width, layer)
            self.track(x, y + width + g, x + 3, y + width + g, width, layer)
        self._row(name, build, name)

    def bga_pad_to_track(self, name, pad, width):
        """A BGA pad of diameter pad and a track of width, their gap around the rule's clearance."""
        gap = self.rule(name).value("clearance")

        def build(x, y, fail):
            fp = self.footprint(x, y, pcbnew.FP_SMD)
            self.pad(fp, x, y, pad, bga=True, net=self.net())
            ty = y + pad / 2 + self.v(gap, fail) + width / 2
            self.track(x - 1, ty, x + 2, ty, width, pcbnew.F_Cu)
        self._row(name, build, name)

    def bga_pad_size(self, name, limit):
        """A BGA pad just under and over limit (the rule's own constraint is not a plain value)."""
        def build(x, y, fail):
            fp = self.footprint(x, y, pcbnew.FP_SMD)
            self.pad(fp, x, y, self.v(limit, fail), bga=True, net=self.net())
        self._row(name, build, name)

    def pad_size_pth(self, name, limit, drill):
        """A plated through-hole pad with drill, its diameter just under and over limit."""
        def build(x, y, fail):
            fp = self.footprint(x, y, pcbnew.FP_THROUGH_HOLE)
            self.pad(fp, x, y, self.v(limit, fail), kind="pth", drill=drill,
                     net=self.net())
        self._row(name, build, name)

    def via_drill(self, name, ring, vtype=None, layers=None):
        """A via with ring, its drill around the rule's hole_size."""
        drill = self.rule(name).value("hole_size")

        def build(x, y, fail):
            d = self.v(drill, fail)
            self.via(x, y, d, d + 2 * ring, vtype, layers)
        self._row(name, build, name)

    def via_ring(self, name, drill, vtype=None, layers=None):
        """A via with drill, its annular ring around the rule's annular_width."""
        ring = self.rule(name).value("annular_width")

        def build(x, y, fail):
            self.via(x, y, drill, drill + 2 * self.v(ring, fail), vtype, layers)
        self._row(name, build, name)

    def via_diameter(self, name, drill):
        """A via with drill, its diameter around the rule's via_diameter."""
        dia = self.rule(name).value("via_diameter")

        def build(x, y, fail):
            self.via(x, y, drill, self.v(dia, fail))
        self._row(name, build, name)

    def via_hole_to_hole(self, name, drill, diameter):
        """Two vias on one net, their holes' gap around the rule's hole_to_hole."""
        h2h = self.rule(name).value("hole_to_hole")

        def build(x, y, fail):
            net = self.net()  # same net: overlapping copper is no short
            self.via(x, y, drill, diameter, net=net)
            self.via(x + drill + self.v(h2h, fail), y, drill, diameter, net=net)
        self._row(name, build, name)

    def hole_to_copper(self, name, layer, hole, width):
        """A non-plated hole and a track of width on layer, their gap around the rule's hole_clearance."""
        gap = self.rule(name).value("hole_clearance")

        def build(x, y, fail):
            fp = self.footprint(x, y, pcbnew.FP_THROUGH_HOLE)
            self.pad(fp, x, y, hole, kind="npth", drill=hole)
            ty = y + hole / 2 + self.v(gap, fail) + width / 2
            self.track(x - 1, ty, x + 2, ty, width, layer)
        self._row(name, build, name)

    def edge_clearance(self, name, width):
        """A 1 mm internal cutout and a track of width, their gap around the rule's edge_clearance."""
        gap = self.rule(name).value("edge_clearance")

        def build(x, y, fail):
            # a 1 x 1 mm internal cutout, with a track below it
            self._cutouts.append((x, y - 0.5, x + 1, y + 0.5))
            ty = y + 0.5 + self.v(gap, fail) + width / 2
            self.track(x - 1, ty, x + 2, ty, width, pcbnew.F_Cu)
        self._row(name, build, name)

    def silk_thickness(self, name, height):
        """A silk text of height, its stroke around the rule's text_thickness."""
        limit = self.rule(name).value("text_thickness")

        def build(x, y, fail):
            self.text(x, y, pcbnew.F_SilkS, height, self.v(limit, fail))
        self._row(name, build, name)

    def silk_height(self, name, thickness):
        """A silk text of stroke thickness, its height around the rule's text_height."""
        limit = self.rule(name).value("text_height")

        def build(x, y, fail):
            self.text(x, y, pcbnew.F_SilkS, self.v(limit, fail), thickness)
        self._row(name, build, name)

    def disallowed_via(self, name, vtype, layers, drill, diameter):
        """A via of vtype on layers (fail) and a through via (pass) of the same size."""
        def build(x, y, fail):
            if fail:
                self.via(x, y, drill, diameter, vtype, layers)
            else:
                self.via(x, y, drill, diameter)
        self._row(name, build, name)

    def mask_web(self, label, pad):
        """Board Setup check, not a custom rule: solder mask minimum web."""
        web, exp = self.mask_min_web, self.mask_expansion

        def build(x, y, fail):
            gap = self.v(web, fail) + 2 * exp  # copper gap for that web
            for dx in (0.0, pad + gap):
                fp = self.footprint(x + dx, y, pcbnew.FP_SMD)
                self.pad(fp, x + dx, y, pad, net=self.net())
        self._row(label, build, expect_check="solder_mask_bridge")

    # output --------------------------------------------------------------
