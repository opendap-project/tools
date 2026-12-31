#!/usr/bin/env python3
"""Build the 3D envelope models (STEP) of the kicad/ library's generated footprints with FreeCAD.

Usage (FreeCAD's command-line interpreter runs the script; arguments go through the environment):

    odw library models --out DIR   (KIGEN_ROOT=DIR freecadcmd model.py)

Reads generator/models/<key>/<footprint>.json (written by kigen.py: boxes in mm, x/y in the
footprint frame with +y down, z from the board surface) and writes
3dmodels/<key>.3dshapes/<footprint>.step. The models are envelopes drawn from the datasheet
body dimensions (parts ADR 0001: OpenDAP's own, scripted, reproducible), not manufacturer
models. stepnorm fixes the header stamp and the product names, so a rebuild is byte-stable.
"""

import glob
import json
import os
import sys

import FreeCAD  # noqa: F401  (provided by freecadcmd)
import Part

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # freecadcmd runs this file alone
import stepnorm  # noqa: E402

ROOT = os.environ["KIGEN_ROOT"]  # the library root, set by odw library models; no default


def build_one(path):
    with open(path) as fh:
        m = json.load(fh)
    solids = []
    for b in m["boxes"]:
        sx, sy, sz = b["size"]
        x, y, z0 = b["at"]
        # KiCad's 3D frame: +y up; the footprint frame has +y down
        solids.append(Part.makeBox(sx, sy, sz, FreeCAD.Vector(x - sx / 2, -y - sy / 2, z0)))
    shape = solids[0]
    for s in solids[1:]:
        shape = shape.fuse(s)
    out = os.path.join(ROOT, "3dmodels", m["library"] + ".3dshapes", m["name"] + ".step")
    # a library or name from the data never writes outside the library root (libconfig.inside, inlined: freecadcmd
    # runs this file alone)
    if os.path.commonpath([os.path.realpath(ROOT), os.path.realpath(out)]) != os.path.realpath(ROOT):
        raise ValueError("%s: outside the library root %s" % (out, ROOT))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    shape.exportStep(out)
    stepnorm.normalise_file(out, m["name"])
    return out


for p in sorted(glob.glob(os.path.join(ROOT, "generator", "models", "*", "*.json"))):
    print(os.path.relpath(build_one(p), ROOT))
