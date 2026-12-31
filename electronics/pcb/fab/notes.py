#!/usr/bin/env python3
"""The fab package's fabrication and assembly notes, from the board facts (board.py), the board's notes
file, the stack-up and, for a flexible circuit, flexfab.py's document. Pure Python 3.11; it never loads
the board.

Usage:
    notes.py --facts board-facts.json --notes FAB-NOTES.toml [--stackup STACKUP.toml]
             [--rev REV] [--flex FLEX.json] [--stackup-file NAME]

Prints the notes as Markdown. The notes file holds `version`, `title`, `[[note]]` (`section`, `text`,
`sources`, optional `confirm`) and `[[question]]` (`id`, `text`, `sources`); a note's `confirm` must
name one of the questions, and prints "To confirm with the fab (Qn)". `{thickness_mm}` in a note's text
is the board's thickness. Exit status: 0 written, 2 usage or file error (a `confirm` naming no question
included).
"""

from __future__ import annotations

import json
import os
import sys
import tomllib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from stackdraw import drill_pairs  # noqa: E402


def _confirm(item, qids):
    q = item.get("confirm", "")
    if not q:
        return ""
    if q not in qids:
        raise ValueError("note confirms %s, which is not a question" % q)
    return " **To confirm with the fab (%s).**" % q


def _drills(facts, stack):
    out = ["Drill files, one per layer pair:", ""]
    if facts["vias"]:
        out += ["- %s to %s, %.3f mm (%s): %d vias" % (v["from"], v["to"], v["drill_mm"], v["type"], v["count"])
                for v in facts["vias"]]
    else:
        pairs = drill_pairs(stack) if stack else []
        out.append("- No vias on the board yet (%d tracks).%s" % (
            facts["tracks"], (" The build's pairs: %s." % ", ".join(pairs)) if pairs else ""))
    out.append("- Vias in SMD pads on the board: %d." % facts["vias_in_pads"])
    return out


def _flex(doc):
    out = ["## Flexible circuit", "", "Process: %s. The coverlay openings are the solder-mask Gerbers; each "
           "stiffener and the bend lines have their own Gerber and are on the flex drawing." % doc["process"], ""]
    if doc.get("stiffeners"):
        out += ["| Stiffener layer | Thickness |", "|---|---|"]
        # Each distinct thickness once (flexfab.thicknesses; that module loads the craft rules, this one does not).
        out += ["| %s | %s |" % (s["layer"], ("%s mm" % ", ".join(dict.fromkeys(s["thickness_mm"])))
                                 if s["thickness_mm"] else "not drawn")
                for s in doc["stiffeners"]]
        out.append("")
    if doc.get("bends"):
        out += ["| Bend zone | Inside radius | Angle | Type |", "|---|---|---|---|"]
        out += ["| %s | %g mm | %g deg | %s |" % (b["name"], b["radius_mm"], b["angle_deg"], b["type"])
                for b in doc["bends"]]
        out.append("")
    return out


def render(facts, stackup_toml=None, notes_toml=None, rev="", flex_doc=None, stackup_file=""):
    """The notes as Markdown. stackup_toml, notes_toml: paths or None; flex_doc: opendap.flex-fab/v1."""
    stack = {}
    if stackup_toml:
        with open(stackup_toml, "rb") as fh:
            stack = tomllib.load(fh)
    notes = {"title": facts["board"], "note": [], "question": []}
    if notes_toml:
        with open(notes_toml, "rb") as fh:
            notes = tomllib.load(fh)
    qids = {q["id"] for q in notes.get("question", [])}
    fmt = {"thickness_mm": "%.3f" % facts["thickness_mm"]}
    lines = ["# %s: fabrication and assembly notes" % notes["title"], "",
             "- Source revision: %s; variant: %s." % (rev or "untracked", facts["variant"]),
             "- %d copper layers%s." % (facts["copper_layers"], ("; " + stack["build"]) if stack.get("build") else ""),
             "- Board thickness: %.3f mm." % facts["thickness_mm"]]
    if stack.get("material"):
        lines.append("- Material: %s." % stack["material"])
    if stackup_file:
        lines.append("- Stack-up, vias and impedance: `%s`." % stackup_file)
    lines += ["- Finish recorded on the board: %s." % (facts["finish"] or "none"), ""]
    sections = []
    for n in notes["note"]:
        if n["section"] not in sections:
            sections.append(n["section"])
    if "Vias" not in sections:
        sections.append("Vias")
    for sec in sections:
        lines += ["## %s" % sec, ""]
        items = ["- %s (%s)%s" % (n["text"].format(**fmt), n["sources"], _confirm(n, qids))
                 for n in notes["note"] if n["section"] == sec]
        lines += items
        if sec == "Vias":
            lines += ([""] if items else []) + _drills(facts, stack)
        lines.append("")
    if flex_doc and flex_doc.get("process", "rigid") != "rigid":
        lines += _flex(flex_doc)
    lines += ["## Parts not fitted", "",
              "Left off the pick-and-place and the BOM; no paste aperture on either paste layer.", "",
              "| Reference | Value | Side | Footprint |", "|---|---|---|---|"]
    lines += ["| %s | %s | %s | %s |" % (d["ref"], d["value"], d["side"], d["fpid"]) for d in facts["dnp"]]
    if not facts["dnp"]:
        lines = lines[:-2] + ["Every part is fitted."]
    if notes.get("question"):
        lines += ["", "## Questions for the fab", ""]
        lines += ["- **%s.** %s (%s)" % (q["id"], q["text"], q["sources"]) for q in notes["question"]]
    return "\n".join(lines) + "\n"


def main(argv):
    if "-h" in argv or "--help" in argv:
        print(__doc__)
        return 0

    def opt(flag):
        return argv[argv.index(flag) + 1] if flag in argv and argv.index(flag) + 1 < len(argv) else None
    if not opt("--facts"):
        print("notes.py: usage: notes.py --facts board-facts.json [--notes F] [--stackup F] [--rev R] [--flex F]",
              file=sys.stderr)
        return 2
    try:
        with open(opt("--facts"), encoding="utf-8") as fh:
            facts = json.load(fh)
        flex = None
        if opt("--flex"):
            with open(opt("--flex"), encoding="utf-8") as fh:
                flex = json.load(fh)
        sys.stdout.write(render(facts, opt("--stackup"), opt("--notes"), opt("--rev") or "", flex,
                                opt("--stackup-file") or ""))
    except (OSError, ValueError, KeyError, tomllib.TOMLDecodeError) as e:
        print("notes.py: %s" % e, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
