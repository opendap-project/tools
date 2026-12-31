#!/usr/bin/env python3
"""`board_edge` on an edge-mount footprint whose body overhangs the board. Runs on the golden fixture's limits; needs no
consumer library and no KiCad."""
from __future__ import annotations

import os
import re
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import libconfig  # noqa: E402

if libconfig.DATA is None:
    libconfig.configure(os.path.join(HERE, "fixtures", "library", "data"), tempfile.mkdtemp())
import kigen  # noqa: E402

EPS = 1e-4


def parse(text):
    """A minimal s-expression reader (libcheck's, without its library setup)."""
    tokens = re.findall(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+', text)
    stack = [[]]
    for t in tokens:
        if t == "(":
            stack.append([])
        elif t == ")":
            done = stack.pop()
            stack[-1].append(done)
        else:
            stack[-1].append(t.strip('"'))
    return stack[0][0]


def find(node, key):
    return [c for c in node if isinstance(c, list) and c and c[0] == key]


def one(node, key):
    f = find(node, key)
    return f[0] if f else None


class BoardEdge(unittest.TestCase):
    """`board_edge` on an edge-mount part whose body overhangs the board (an SMA jack): the coordinate, in the data
    frame, of the board edge along the mating axis. The silk stays on the board, 0.5 mm inside that edge (CRAFT-08),
    not 0.5 mm inside the body's mating face; without `mating_side` it is refused."""
    FIXTURE = {"part": {"mpn": "FIXTURE", "library": "Fixture"}, "pins": [{"number": "1"}, {"number": "2"}],
               "footprint": {"name": "Fixture", "body": {"x": 6.35, "y": 13.33, "z": 6.35}, "body_offset": [0.0, -2.855],
                             "mating_side": "top", "board_edge": 0.0,
                             "pads": [{"number": "1", "at": [0.0, 1.9], "size": [1.27, 3.6]},
                                      {"number": "2", "at": [-2.825, 2.1], "size": [1.35, 4.2]},
                                      {"number": "2", "at": [2.825, 2.1], "size": [1.35, 4.2]}]}}

    def silk(self, fixture):
        text, _ = kigen.footprint(fixture)
        n = parse(text)
        out = []
        for kind in ("fp_line", "fp_poly"):
            for item in find(n, kind):
                if one(item, "layer")[1] != "F.SilkS":
                    continue
                if kind == "fp_line":
                    w = float(one(one(item, "stroke"), "width")[1])
                    out += [(float(one(item, k)[2]), w) for k in ("start", "end")]
                else:
                    out += [(float(pt[2]), 0.0) for pt in find(one(item, "pts"), "xy")]
        return out

    def test_silk_stays_on_the_board(self):
        edge = 0.0 + 2.855                      # the data frame's edge in the anchor frame (body centroid)
        pts = self.silk(self.FIXTURE)
        self.assertTrue(pts)
        for y, w in pts:
            self.assertGreaterEqual(y - w / 2 - edge, kigen.SILK_EDGE_CLR - EPS, y)

    def test_needs_a_mating_side(self):
        import copy
        f = copy.deepcopy(self.FIXTURE)
        del f["footprint"]["mating_side"]
        with self.assertRaises(ValueError):
            kigen.footprint(f)


if __name__ == "__main__":
    unittest.main()
