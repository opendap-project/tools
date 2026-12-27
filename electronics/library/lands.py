"""Footprint-only lands: footprints the library draws for parts placed with a generic symbol.

A land is one data file, `generator/lands/<key>/<name>.toml`, for a part that a design places with a generic
symbol (KiCad's `Device:L`, `Device:R`, `Switch:SW_Push`, a test point) and an orderable part number set on the
placed part: an inductor family, a shunt resistor range, a tactile switch, a test pad. It has no symbol and no pin
table; `kigen.py` writes its footprint into `footprints/<key>.pretty/` with the same craft rules as a part's.

    [land]       datasheet (the document of the land drawing), notes, polarised (true: pin-1 mark, CRAFT-13)
    [footprint]  as a part's [footprint] (README "Data file"), plus
                 envelope = "<name>"   the 3D model is the envelopes.toml entry <key>/<name> (no box model here)
                 model = false         no 3D model (a bare copper pad)
                 silk_outline = false  no silk body outline (a land meant to stand against a board edge)
    [[checks]]   as a part's: the drawing values the footprint is checked against

Needs Python 3.11 or later (tomllib).
"""

from __future__ import annotations

import json
import os
import tomllib

import libconfig

ROOT = libconfig.out()
LANDS = libconfig.data("lands")
ENVELOPES = libconfig.data("envelopes.toml")


def _envelopes(path=ENVELOPES):
    with open(path, "rb") as fh:
        return {(e["key"], e["name"]) for e in tomllib.load(fh).get("envelope", [])}


def load(folder=LANDS, envelopes=None):
    """Every land as a part-shaped dict for kigen.footprint: part (library, mpn = the land's name, datasheet),
    pins (none), footprint, checks, land, _path. A malformed land raises ValueError."""
    env = _envelopes() if envelopes is None else envelopes
    out = []
    if not os.path.isdir(folder):
        return out
    for key in sorted(os.listdir(folder)):
        d = os.path.join(folder, key)
        if not os.path.isdir(d):
            continue
        for f in sorted(x for x in os.listdir(d) if x.endswith(".toml")):
            path = os.path.join(d, f)
            with open(path, "rb") as fh:
                data = tomllib.load(fh)
            land, fp = data.get("land", {}), data.get("footprint", {})
            name = fp.get("name")
            if name != f[:-5]:
                raise ValueError(f"{path}: footprint name {name!r} is not the file name")
            if not isinstance(land.get("polarised"), bool):
                raise ValueError(f"{path}: [land] polarised must be true or false")
            if not land.get("datasheet"):
                raise ValueError(f"{path}: [land] datasheet missing")
            if not data.get("checks"):
                raise ValueError(f"{path}: no [[checks]]")
            if "envelope" in fp and (key, fp["envelope"]) not in env:
                raise ValueError(f"{path}: envelope {key}/{fp['envelope']} is not in envelopes.toml")
            if "envelope" not in fp and fp.get("model", True):
                raise ValueError(f"{path}: a land names its envelope or sets model = false")
            fp = dict(fp, polarised=land["polarised"], datasheet=fp.get("datasheet", land["datasheet"]))
            out.append({"part": {"library": key, "mpn": name, "datasheet": land["datasheet"]}, "pins": [],
                        "footprint": fp, "checks": data["checks"], "land": land, "_path": path})
    return out


def build(out, footprint, lands=None):
    """Write each land's footprint with kigen's `footprint`; lands draw no box model (theirs is an envelope)."""
    written = []
    for p in load() if lands is None else lands:
        text, _ = footprint(p)
        path = libconfig.inside(os.path.join(out, "footprints", p["part"]["library"] + ".pretty",
                                             p["footprint"]["name"] + ".kicad_mod"), out)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(text)
        written.append(path)
    return written


if __name__ == "__main__":
    print(json.dumps([p["footprint"]["name"] for p in load()], indent=1))
