"""The drill files a board's vias need: one per layer pair that is not the through pair (pure Python).

A board with blind or buried vias or microvias is drilled pair by pair (a laser pair such as L6-L5, a buried
pair such as L2-L5); KiCad's drill export writes one Excellon file per pair, named after the board and the
pair's two layers, front, back and in<n> (<name>-in4-back.drl, KiCad 10.0.7). `missing` gives each pair the
board's vias use that has no such file, so the fab package and its check refuse a board whose drill set is short.
"""

from __future__ import annotations

import re


def token(layer):
    """KiCad's drill file name for a copper layer: front, back or in<n>."""
    if layer == "F.Cu":
        return "front"
    if layer == "B.Cu":
        return "back"
    m = re.fullmatch(r"In(\d+)\.Cu", layer)
    if not m:
        raise ValueError("not a copper layer: %s" % layer)
    return "in" + m.group(1)


def pairs(vias, copper_layers):
    """The layer pairs (top, bottom) of the vias that are not through vias, from the board facts' vias."""
    outer = {"F.Cu", "B.Cu"}
    out = set()
    for v in vias:
        if {v["from"], v["to"]} == outer and copper_layers >= 2:
            continue
        out.add((v["from"], v["to"]))
    return sorted(out)


def board_vias(text):
    """The vias of a .kicad_pcb as the board facts list them ({from, to}), read from the file's text (KiCad 10
    writes each top-level item from a tab at the start of a line): no KiCad needed."""
    out = []
    for m in re.finditer(r"\n\t\(via\b(.*?)\n\t\)", text, re.S):
        lay = re.search(r'\(layers\s+"([^"]+)"\s+"([^"]+)"\)', m.group(1))
        if lay:
            out.append({"from": lay.group(1), "to": lay.group(2)})
    return out


def missing(name, vias, copper_layers, files):
    """The via layer pairs (top, bottom) with no drill file among `files` (base names)."""
    have = set()
    for f in files:
        m = re.fullmatch(re.escape(name) + r"-(front|back|in\d+)-(front|back|in\d+)(?:-[A-Za-z]+)?\.drl", f)
        if m:
            have.add(frozenset(m.groups()))
    return [p for p in pairs(vias, copper_layers) if frozenset(token(x) for x in p) not in have]
