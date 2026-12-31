#!/usr/bin/env python3
"""The STEP models are byte-stable: the same data gives the same bytes, whatever else the run exports.

OpenCASCADE's STEP writer stamps the file with the time and names each product "Open CASCADE STEP
translator <version> <n>", n counting the exports of the session, so one model's bytes depended on
how many models the same FreeCAD process had written before it. stepnorm.normalise fixes both
from the model's own name. The FreeCAD cases run only where freecadcmd is installed ($FREECADCMD,
else library.FREECADCMD) and build two tiny fixture roots: the same BGA alone and after another.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.path.dirname(HERE)
sys.path.insert(0, ENGINE)

import stepnorm  # noqa: E402

HEADER = """ISO-10303-21;
HEADER;
FILE_DESCRIPTION(('FreeCAD Model'),'2;1');
FILE_NAME('/tmp/x/Part.step','2026-12-31T10:11:12',('Author'),(''),
  'Open CASCADE STEP processor 7.8','FreeCAD','Unknown');
FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));
ENDSEC;
DATA;
#7 = PRODUCT('Open CASCADE STEP translator 7.8 %d',
  'Open CASCADE STEP translator 7.8 %d','',(#8));
ENDSEC;
END-ISO-10303-21;
"""


class Normalise(unittest.TestCase):
    def test_header_and_product_from_the_name(self):
        out = stepnorm.normalise(HEADER % (3, 3), "Part")
        self.assertIn("FILE_NAME('Part.step','%s'" % stepnorm.STAMP, out)
        self.assertIn("#7 = PRODUCT('Part','Part','',(#8));", out)
        self.assertNotIn("translator", out)
        self.assertNotIn("2026-12-31T10:11:12", out)

    def test_session_counter_does_not_reach_the_bytes(self):
        self.assertEqual(stepnorm.normalise(HEADER % (1, 1), "Part"), stepnorm.normalise(HEADER % (7, 7), "Part"))

    def test_idempotent(self):
        once = stepnorm.normalise(HEADER % (2, 2), "Part")
        self.assertEqual(stepnorm.normalise(once, "Part"), once)


def _freecadcmd():
    import library
    cmd = os.environ.get("FREECADCMD", library.FREECADCMD)
    return cmd if os.access(cmd, os.X_OK) else None


BGA = {"library": "fixture", "body": [2.0, 2.0, 0.5], "standoff": 0.2, "ball": 0.3,
       "balls": [[-0.5, -0.5], [0.5, -0.5], [-0.5, 0.5], [0.5, 0.5]]}


@unittest.skipUnless(_freecadcmd(), "freecadcmd not installed")
class Rebuild(unittest.TestCase):
    """bga_model.py and model.py on fixture roots: the target model's bytes do not depend on the run."""

    def _root(self, tmp, tag, names, kind):
        root = os.path.join(tmp, tag)
        folder = os.path.join(root, "generator", "bga" if kind == "bga" else "models", "fixture")
        os.makedirs(folder)
        for n in names:
            if kind == "bga":
                data, fname = dict(BGA, name=n), n + ".model.json"
            else:
                data = {"library": "fixture", "name": n, "boxes": [{"size": [1.0, 0.5, 0.4], "at": [0, 0, 0]},
                                                                   {"size": [0.2, 0.2, 0.1], "at": [0.6, 0, 0]}]}
                fname = n + ".json"
            with open(os.path.join(folder, fname), "w") as fh:
                json.dump(data, fh)
        return root

    def _build(self, root, script):
        env = dict(os.environ, KIGEN_ROOT=root)
        r = subprocess.run([_freecadcmd(), os.path.join(ENGINE, script)], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def _bytes(self, root, name):
        with open(os.path.join(root, "3dmodels", "fixture.3dshapes", name + ".step"), "rb") as fh:
            return fh.read()

    def _check(self, kind, script):
        with tempfile.TemporaryDirectory() as tmp:
            alone = self._root(tmp, "alone", ["B_target"], kind)
            after = self._root(tmp, "after", ["A_first", "B_target"], kind)
            for root in (alone, after, alone):
                self._build(root, script)
            target = self._bytes(alone, "B_target")
            self.assertEqual(target, self._bytes(after, "B_target"), "bytes depend on the models exported before")
            self._build(alone, script)
            self.assertEqual(target, self._bytes(alone, "B_target"), "a rebuild changes the bytes")
            self.assertNotIn(b"STEP translator", target)

    def test_bga_model(self):
        self._check("bga", "bga_model.py")

    def test_envelope_model(self):
        self._check("models", "model.py")


if __name__ == "__main__":
    unittest.main()
