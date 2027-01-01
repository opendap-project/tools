#!/usr/bin/env python3
"""Checks of the FPC-tail footprints (fpctail.py): up to date with the data, the data's [[checks]], and the
flex layer roles every tail carries. Run: odw library test --data DIR --out DIR test_fpctail (kicad-cli loads and plots the
library in test_library.py, with every other library)."""
import glob
import os
import re
import sys
import tempfile
import tomllib
import unittest

import libenv  # noqa: E402,F401  the library under test


import fpctail  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(fpctail.__file__)), "..", "pcb", "craft"))

DATA = sorted(glob.glob(os.path.join(fpctail.TAILS, "*", "*.toml")))


class Tails(unittest.TestCase):
    def test_up_to_date(self):
        self.assertEqual(fpctail.main(["--check"]), 0)

    def test_data_has_tails(self):
        self.assertGreaterEqual(len(DATA), 3)

    def test_roles(self):
        for path in DATA:
            with open(path, "rb") as fh:
                data = tomllib.load(fh)
            name, body = fpctail.footprint(data)
            t = data["tail"]
            with self.subTest(name=name):
                self.assertIn('(layer "Edge.Cuts")', body)
                self.assertIn('(fp_rect\n\t\t(start %s 0)' % fpctail.num(-t["width"] / 2), body)  # coverlay opening
                layer = fpctail.STIFFENER_LAYERS[(t["stiffener"]["material"], t["stiffener"]["side"])]
                self.assertIn('(layer "%s")' % layer, body)
                self.assertIn("t=${Stiffener_t}", body)
                self.assertIn('(property "Stiffener_t" ""', body)
                self.assertNotIn("F.Paste", body)
                self.assertIn("exclude_from_bom", body)
                self.assertEqual("TAIL-NO-BACK-COPPER" in body, bool(t["back_copper_keepout"]))
                xs = [float(m) for m in re.findall(r"\(start (-?[0-9.]+) [0-9.-]+\)\n\t\t\(end", body)]
                self.assertAlmostEqual(min(xs), -t["width"] / 2 - 0.25)

    def test_pin1_mark(self):
        """CRAFT-13: a closed triangle on F.SilkS past the tail's end, next to contact 1 by the craft rule."""
        import pin1
        for path in DATA:
            with open(path, "rb") as fh:
                data = tomllib.load(fh)
            name, body = fpctail.footprint(data)
            t = data["tail"]
            with self.subTest(name=name):
                marks = re.findall(r'\(fp_poly\n\t\t\(pts\n((?:\t\t\t\(xy [-0-9.]+ [-0-9.]+\)\n)+)\t\t\)\n'
                                   r'(?:.*\n){0,6}?\t\t\(layer "F.SilkS"\)', body)
                self.assertEqual(len(marks), 1)
                pts = [tuple(map(float, m)) for m in re.findall(r"\(xy ([-0-9.]+) ([-0-9.]+)\)", marks[0])]
                xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                centre = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)
                lands = [(n, (x - w / 2, y - h / 2, x + w / 2, y + h / 2)) for n, x, y, w, h in fpctail.pads(t)]
                w = t["width"] / 2
                ok = pin1.next_to_pin1(centre, (-w, 0, w, t["length"]), lands, "1")
                self.assertEqual('(property "Craft_Exempt" "CRAFT-13: ' in body, not ok)  # else exempt, with why
                self.assertLessEqual(max(abs(x) for x in xs) + fpctail.MARK_STROKE / 2, w - fpctail.MARK_EDGE + 1e-9)  # CRAFT-08
                self.assertGreaterEqual(min(ys), t["length"] + 0.15)   # clear of the connector's end of the tail

    def test_bad_check_fails(self):
        with open(DATA[0], "rb") as fh:
            data = tomllib.load(fh)
        data["checks"] = [{"kind": "pad_count", "value": 1}]
        self.assertTrue(fpctail.check_data(data, "x"))

    def test_stale_file_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(fpctail.main(["--out", tmp, DATA[0]]), 0)
            target = glob.glob(os.path.join(tmp, "*.kicad_mod"))[0]
            with open(target, "a") as fh:
                fh.write(" ")
            self.assertEqual(fpctail.main(["--check", "--out", tmp, DATA[0]]), 1)


if __name__ == "__main__":
    unittest.main()
