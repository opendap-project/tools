#!/usr/bin/env python3
"""Checks for the footprint-only lands (lands.py, generator/lands/<key>/<name>.toml).

The lands run the same footprint checks as the parts (test_footprints.Footprints: craft, drawing values, pads as
transcribed), each land's 3D model resolves to a built STEP, and a malformed land is refused.
"""

from __future__ import annotations

import os
import tempfile
import unittest

import libenv  # noqa: E402,F401  the library under test
import lands  # noqa: E402
import libcheck  # noqa: E402
import test_footprints  # noqa: E402

LANDS = lands.load()


class Lands(unittest.TestCase):
    def run_with_lands(self, method):
        saved = test_footprints.PARTS
        test_footprints.PARTS = LANDS
        try:
            getattr(test_footprints.Footprints, method)(self)
        finally:
            test_footprints.PARTS = saved

    def test_some(self):
        self.assertGreater(len(LANDS), 0)

    def test_craft(self):
        self.run_with_lands("test_craft")

    def test_drawing_values(self):
        self.run_with_lands("test_drawing_values")

    def test_pads_as_transcribed(self):
        self.run_with_lands("test_pads_as_transcribed")

    def test_models(self):
        for p in LANDS:
            fp, key = p["footprint"], p["part"]["library"]
            with open(libcheck.fp_path(p)) as fh:
                text = fh.read()
            with self.subTest(land=fp["name"]):
                if fp.get("model", True) is False:
                    self.assertNotIn("(model ", text)
                    continue
                step = os.path.join(libcheck.ROOT, "3dmodels", key + ".3dshapes", fp["envelope"] + ".step")
                self.assertTrue(os.path.exists(step), step)
                self.assertIn("%s.3dshapes/%s.step" % (key, fp["envelope"]), text)

    def test_bad_lands_refused(self):
        good = ('[land]\ndatasheet = "d"\npolarised = false\n[footprint]\nname = "X"\nenvelope = "E"\n'
                'body = { x = 1.0, y = 1.0, z = 1.0 }\n[[checks]]\nkind = "pad_count"\nvalue = 1\n')
        bad = {
            "name": good.replace('name = "X"', 'name = "Y"'),
            "polarised": good.replace("polarised = false\n", ""),
            "datasheet": good.replace('datasheet = "d"\n', ""),
            "checks": good.split("[[checks]]")[0],
            "envelope": good.replace('envelope = "E"', 'envelope = "F"'),
            "model": good.replace('envelope = "E"\n', ""),
        }
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "k"))
            path = os.path.join(d, "k", "X.toml")
            open(path, "w").write(good)
            self.assertEqual(len(lands.load(d, {("k", "E")})), 1)
            for why, text in bad.items():
                with self.subTest(bad=why):
                    open(path, "w").write(text)
                    with self.assertRaises(ValueError):
                        lands.load(d, {("k", "E")})


if __name__ == "__main__":
    unittest.main()
