#!/usr/bin/env python3
"""What a flex board's fab package needs: the process, the flex role layers in use, the bend zones and the
stiffeners, and the fab-gate checks a flex order cannot go without (RFC 0023 §4).

Usage: flexfab.py BOARD.kicad_pcb [--config PROJECT.craft.toml] [--table | --errors | --layers | --empty-roles | --process]

Prints opendap.flex-fab/v1 as JSON (or, with --table, the flex table the package writes for the fab):
process, layers (id, name, role, items), empty_roles (the roles of enabled role layers with nothing on them), bends (name, radius, angle, type), stiffeners (layer, thickness
texts) and errors. --errors, --layers and --empty-roles print one item per line instead: the errors,
the role layer ids in use, the roles of the enabled role layers left empty; --process prints the
process. Exit status: 0 no error (or a rigid board), 1 errors, 2 usage error.

Reads the board as text (no pcbnew), so it runs with any Python 3.11. The role table and the notes terms
are the craft rules' (craft/rules.toml, CRAFT-201 and CRAFT-212); the full geometry checks are
`odw craft check` (pcb/craft/flexcheck.py).
"""

import json
import os
import re
import sys
import tomllib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "craft"))
import craftrules  # noqa: E402

SCHEMA = "opendap.flex-fab/v1"
RULES = craftrules.load()
ROLES = dict(s.split("=", 1) for s in RULES.limit("CRAFT-201", "role_layers"))
TERMS = RULES.limit("CRAFT-212", "notes_terms")
BEND = re.compile(r"^BEND(\d+)_R([0-9.]+)_A([0-9.]+)_([SD])$")


def layer_table(text):
    """Canonical user-layer id -> the name the board gives it."""
    head = text.split("(setup", 1)[0]
    return {m.group(1): (m.group(2) or m.group(1))
            for m in re.finditer(r'\(\d+ "(User\.\d+)" user(?: "([^"]*)")?\)', head)}


def items_on(text, layer):
    body = text.split("(setup", 1)[-1]
    return len(re.findall(r'\(layer "%s"\)' % re.escape(layer), body))


def texts(text, layers):
    """Every board text on one of the layers: (string, layer)."""
    out = []
    for m in re.finditer(r'\((?:gr_text|fp_text user|text) "((?:[^"\\]|\\.)*)"(.*?)\(layer "([^"]+)"', text, re.S):
        if m.group(3) in layers and "(gr_text" not in m.group(2) and "(fp_text" not in m.group(2):
            out.append(m.group(1).replace('\\"', '"').replace("\\n", "\n"))
    return out


def analyse(pcb, cfg):
    with open(pcb, encoding="utf-8") as fh:
        text = fh.read()
    names = layer_table(text)
    process = cfg.get("process", "rigid")
    doc = {"schema": SCHEMA, "board": os.path.basename(pcb), "process": process,
           "layers": [], "bends": [], "stiffeners": [], "errors": []}
    doc["empty_roles"] = []
    for lid, role in ROLES.items():
        n = items_on(text, lid)
        if n:
            doc["layers"].append({"id": lid, "name": names.get(lid, lid), "role": role, "items": n})
        elif lid in names:
            doc["empty_roles"].append(role)
    if process == "rigid":
        if doc["layers"]:
            doc["errors"].append("process is rigid but the board draws on flex role layers: set process in the craft configuration")
        return doc
    for layer in doc["layers"]:
        if layer["name"] != layer["role"]:
            doc["errors"].append("%s is named %r, not %r (CRAFT-201)" % (layer["id"], layer["name"], layer["role"]))
        if ".Stiffener." in layer["role"]:
            t = [m.group(1) for s in texts(text, {layer["id"]}) for m in [re.search(r"\bt\s*=\s*([0-9.]+)", s)] if m]
            doc["stiffeners"].append({"layer": layer["role"], "thickness_mm": t})
    for name in re.findall(r'\(name "(BEND[^"]*)"\)', text):
        m = BEND.match(name)
        if not m:
            doc["errors"].append("rule area %r: not BEND<n>_R<mm>_A<deg>_<S|D> (CRAFT-204)" % name)
            continue
        doc["bends"].append({"name": name, "radius_mm": float(m.group(2)), "angle_deg": float(m.group(3)),
                             "type": "static" if m.group(4) == "S" else "dynamic"})
    notes = "\n".join(s for s in texts(text, {"Cmts.User", "Dwgs.User"}) if re.search(r"fab(rication)? notes", s, re.I))
    missing = [t for t in TERMS if t not in notes.lower()]
    if missing:
        doc["errors"].append("fabrication notes do not name: %s (CRAFT-212)" % ", ".join(missing))
    if "coverlay_expansion_mm" not in cfg:
        doc["errors"].append("no coverlay_expansion_mm in the craft configuration: the fab's coverlay opening "
                             "is not published; record the fab's figure (CRAFT-208)")
    return doc


def thicknesses(stiffener):
    """A stiffener layer's distinct thickness texts, in drawing order, as one string ("0.2, 0.3"); one stiffener
    outline per text, so a layer with several outlines of one thickness names it once."""
    return ", ".join(dict.fromkeys(stiffener["thickness_mm"]))


def table(doc):
    lines = ["Flex fabrication table: %s (process %s)" % (doc["board"], doc["process"]), "", "Layers:"]
    lines += ["  %-8s %-18s %d item(s)" % (l["id"], l["name"], l["items"]) for l in doc["layers"]]
    lines += ["", "Stiffeners:"] + ["  %-18s t = %s mm" % (s["layer"], thicknesses(s) or "?")
                                    for s in doc["stiffeners"]]
    lines += ["", "Bends:"] + ["  %-20s inside radius %g mm, angle %g deg, %s" % (b["name"], b["radius_mm"],
                                                                              b["angle_deg"], b["type"])
                               for b in doc["bends"]]
    return "\n".join(lines) + "\n"


def main(argv):
    args = [a for i, a in enumerate(argv) if not a.startswith("--") and (i == 0 or argv[i - 1] != "--config")]
    if "-h" in argv or "--help" in argv or len(args) < 1 or not args[0].endswith(".kicad_pcb"):
        print(__doc__)
        return 0 if ("-h" in argv or "--help" in argv) else 2
    pcb = args[0]
    cfg_path = argv[argv.index("--config") + 1] if "--config" in argv else pcb[: -len(".kicad_pcb")] + ".craft.toml"
    cfg = {}
    if os.path.exists(cfg_path):
        try:
            with open(cfg_path, "rb") as fh:
                cfg = tomllib.load(fh)
        except (OSError, tomllib.TOMLDecodeError) as e:
            print("flexfab.py: %s: %s" % (cfg_path, e), file=sys.stderr)
            return 2
    if cfg.get("process", "rigid") not in ("rigid", "flex", "rigid-flex"):
        print("flexfab.py: %s: process must be rigid, flex or rigid-flex" % cfg_path, file=sys.stderr)
        return 2
    doc = analyse(pcb, cfg)
    if "--table" in argv:
        print(table(doc), end="")
    elif "--errors" in argv:
        print("".join(e + "\n" for e in doc["errors"]), end="")
    elif "--layers" in argv:
        print("".join(l["id"] + "\n" for l in doc["layers"]), end="")
    elif "--process" in argv:
        print(doc["process"])
        return 0
    elif "--empty-roles" in argv:
        print("".join(n + "\n" for n in doc["empty_roles"]), end="")
    else:
        print(json.dumps(doc, indent=2))
    return 1 if doc["errors"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
