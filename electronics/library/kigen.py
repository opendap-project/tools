#!/usr/bin/env python3
"""Generate the kicad/ library's symbols, footprints and 3D envelope models from part data files.

Usage:
    odw library kigen --data DIR --out DIR [--check] [PART.toml ...]

Each part is one TOML file under generator/parts/<key>/ (schema: generator/README.md). Every
dimension in it cites the manufacturer document and page it was transcribed from. The generator
writes:

    symbols/<key>.kicad_sym                     one symbol per part (Manufacturer and MPN fields)
    footprints/<key>.pretty/<name>.kicad_mod     one footprint per distinct footprint name
    generator/models/<key>/<name>.json          the envelope boxes for model.py (STEP)

and, from generator/envelopes.toml, the envelope boxes of lands the library does not draw (KiCad
stock footprints without a KiCad 10 model, project lands of OpenDAP boards).

Conventions (kicad/docs/specs/pcb-craft-standard.md and the KiCad Library Conventions, KLC):
SMD anchor at the body centroid, THT anchor at pin 1 (CRAFT-15); silk 0.15 mm stroke (CRAFT-05),
0.15 mm clear of pads and paste apertures (CRAFT-07), none on the mating face of an edge
connector (`mating_side`) and none within 0.5 mm of it (CRAFT-08), reference 1.0 x 0.15 mm (CRAFT-02); filled pin-1 triangle without
stroke, outside the body (CRAFT-13); fab body outline 0.10 mm with the pin-1 chamfer at
the body corner on pin 1's side and ${REFERENCE} (KLC F5.2, CRAFT-11); courtyard 0.05 mm on a 0.01 mm grid, clearance by class
(KLC F5.3), grown to cover the pin-1 mark.
An SMD pad with `side = "back"` is drawn on B.Cu, B.Mask and B.Paste: the back legs of an edge-mount
connector that straddles the board.
A body that overhangs the board edge (an edge-mount SMA jack) names that edge with `board_edge`, its coordinate
on the mating axis in the data frame; the silk then stops 0.5 mm inside the board edge, not inside the body's
mating face (CRAFT-08), and `board_edge` without `mating_side` is refused.

--check regenerates into a temporary directory and exits 1 if any committed file differs.
The writers are modules of their own: kisexpr.py (s-expressions), kifootprint.py (footprints), kisymbol.py
(symbols); kigen.py loads the data, builds the library and checks it.

Needs Python 3.11 or later (tomllib).
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import tomllib

import datacheck
import libconfig
import stockmodels
import custom_pads  # noqa: F401  kigen.custom_pads: test_library's pad fixtures
import lands
import symlib
# the writers, re-exported: generic.py and test_library.py use them through kigen
from kifootprint import SILK_EDGE_CLR, chamfer_corner, footprint, frame, pin1_number, pin1_triangle  # noqa: F401
from kisexpr import GENERATOR, S, Sym, dump, num  # noqa: F401
from kisymbol import PIN_LEN, SYM_VERSION, pin_length, symbol_lib  # noqa: F401

ROOT = libconfig.out()
PARTS = libconfig.data("parts")
ENVELOPES = libconfig.data("envelopes.toml")


def load_parts(paths=None):
    if not paths:
        paths = []
        for lib in sorted(os.listdir(PARTS)):
            d = os.path.join(PARTS, lib)
            if os.path.isdir(d):
                paths += [os.path.join(d, f) for f in sorted(os.listdir(d)) if f.endswith(".toml")]
    parts = []
    for p in paths:
        with open(p, "rb") as fh:
            data = tomllib.load(fh)
        data["_path"] = p
        parts.append(data)
    return parts


def load_envelopes(path=ENVELOPES):
    """The [[envelope]] entries of envelopes.toml: key, name, land, cite, boxes; stock and mpns (stockmodels.py)."""
    with open(path, "rb") as fh:
        data = tomllib.load(fh)
    out = data.get("envelope", [])
    seen = set()
    for e in out:
        for k in ("key", "name", "land", "cite", "boxes"):
            if not e.get(k):
                raise ValueError("envelope %s: no %s" % (e.get("name"), k))
        if (e["key"], e["name"]) in seen:
            raise ValueError("envelope %s/%s twice" % (e["key"], e["name"]))
        seen.add((e["key"], e["name"]))
        for b in e["boxes"]:
            if len(b["size"]) != 3 or len(b["at"]) != 3 or min(b["size"]) <= 0:
                raise ValueError("envelope %s: a box needs size [x, y, z] > 0 and at [x, y, z0]" % e["name"])
    stockmodels.validate(out)                    # stock / mpns: each stock footprint resolves to one envelope
    return out


def envelope_model(e):
    return {"name": e["name"], "library": e["key"], "source": "envelope from %s" % e["cite"],
            "boxes": [{"size": [float(v) for v in b["size"]], "at": [float(v) for v in b["at"]]} for b in e["boxes"]]}


def build(out, parts, envelopes=None):
    libs = {}
    written = []
    for e in (load_envelopes() if envelopes is None else envelopes):
        path = libconfig.inside(os.path.join(out, "generator", "models", e["key"], e["name"] + ".json"), out)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            json.dump(envelope_model(e), fh, indent=2, sort_keys=True)
            fh.write("\n")
        written.append(path)
    for p in parts:
        libs.setdefault(p["part"]["library"], []).append(p)
    for lib, lp in sorted(libs.items()):
        path = libconfig.inside(os.path.join(out, "symbols", lib + ".kicad_sym"), out)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(symlib.merged(lib, GENERATOR, symbol_lib(lp)))
        written.append(path)
        seen = {}
        for p in lp:
            text, model = footprint(p)
            name = p["footprint"]["name"]
            if name in seen:
                if seen[name] != text:
                    raise ValueError("%s: footprint %s differs between parts" % (lib, name))
                continue
            seen[name] = text
            path = libconfig.inside(os.path.join(out, "footprints", lib + ".pretty", name + ".kicad_mod"), out)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as fh:
                fh.write(text)
            written.append(path)
            path = libconfig.inside(os.path.join(out, "generator", "models", lib, name + ".json"), out)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as fh:
                json.dump(model, fh, indent=2, sort_keys=True)
                fh.write("\n")
            written.append(path)
    written += lands.build(out, footprint)
    return written


def main(argv):
    check = "--check" in argv
    out = ROOT
    args = [a for a in argv if not a.startswith("--")]
    if "--out" in argv:
        out = argv[argv.index("--out") + 1]
        args = [a for a in args if a != out]
    parts = load_parts(args or None)
    if not check:
        for w in build(out, parts):
            print(os.path.relpath(w, out))
        return 0
    found = datacheck.findings(parts, libconfig.data(), everything=not args)
    for f in found:
        print("data: " + f)
    tmp = tempfile.mkdtemp()
    try:
        bad = []
        for w in build(tmp, parts):
            rel = os.path.relpath(w, tmp)
            mine = os.path.join(ROOT, rel)
            if not os.path.exists(mine) or open(mine).read() != open(w).read():
                bad.append(rel)
        for b in bad:
            print("out of date: " + b)
        return 1 if bad or found else 0
    finally:
        shutil.rmtree(tmp)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
