"""The documentation-layer checks of the OpenDAP PCB craft standard (§7, §8): fabrication notes (CRAFT-60), the
stackup table (CRAFT-61), dimensions (CRAFT-62) and mask and silk colours (CRAFT-71), for pcb-craft-check.py."""

from __future__ import annotations

import re

import pcbmodel
from pcbmodel import Check, shown, stackup_colours


def check_docs(b, out):
    c60 = Check("CRAFT-60", "Q2", "Fabrication notes on the board's documentation layers")
    c61 = Check("CRAFT-61", "Q2", "Stackup table on the board's documentation layers")
    c62 = Check("CRAFT-62", "Q2", "Board dimensions on User.Drawings")
    c71 = Check("CRAFT-71", "Q2", "Mask and silk colours recorded in the stackup, both sides alike")
    user = (pcbmodel.pcbnew.Cmts_User, pcbmodel.pcbnew.Dwgs_User)
    notes = [d for d in b.board.GetDrawings() if d.GetClass() in ("PCB_TEXT", "PCB_TEXTBOX")
             and d.GetLayer() in user and re.search(r"fabrication notes|fab notes", shown(d), re.I)]
    if not notes:
        c60.fail("no text titled 'Fabrication notes' on User.Comments or User.Drawings")
    tables = [g for g in b.board.Groups() if "stackup" in g.GetName().lower()]
    tables += [d for d in b.board.GetDrawings() if d.GetClass() == "PCB_TABLE" and d.GetLayer() in user]
    if not tables:
        c61.fail("no stackup table (Place > Add Stackup Table) on a User layer")
    dims = [d for d in b.board.GetDrawings() if d.GetClass().startswith("PCB_DIM_") and d.GetLayer() == pcbmodel.pcbnew.Dwgs_User]
    if len(dims) < 2:
        c62.fail(f"{len(dims)} dimension(s) on User.Drawings, need at least 2 (outline width and height)")
    colours = stackup_colours(b.raw)
    for pair in (("F.Mask", "B.Mask"), ("F.SilkS", "B.SilkS")):
        got = [colours.get(layer) for layer in pair]
        if not all(got):
            c71.fail(f"no colour recorded for {', '.join(l for l, g in zip(pair, got) if not g)} in the stackup")
        elif got[0] != got[1]:
            c71.fail(f"{pair[0]} {got[0]} and {pair[1]} {got[1]} differ")
    if colours:
        c71.info.append(", ".join(f"{k} {v}" for k, v in sorted(colours.items())))
    out += [c60, c61, c62, c71]
