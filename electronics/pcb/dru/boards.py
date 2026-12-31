#!/usr/bin/env python3
"""odw dru board|test: a rule set's test boards from data (testboard.toml, opendap.dru-testboard/v1; HL-20).

A rule set's test board holds one failing and one passing object per rule, each sized from the rule's own value
(TestBoard in testboard.py). Its rows are data, `<set>/test/testboard.toml`:

    schema = "opendap.dru-testboard/v1"
    [[board]]                     name, copper_layers; optional prefix, mask_expansion, mask_min_web, net_classes
    [values]                      w = { rule = "{prefix}Track width", constraint = "track_width", offset = 0.02 }
                                  dia = { value = "w", scale = 2, offset = 0.25 }        (offset + scale * w)
    [[row]]                       kind = a TestBoard fixture (track_width, via_drill, mask_web, ...), name, its
                                  arguments (numbers, value names, { mil = n }, layer names, vtype, layers)
    [[row]] kind = "draw"         label, rule, check, count, extra; [[row.fail]] and [[row.pass]] shapes (text, line,
                                  track, via, footprint, rule_area) at millimetres from the row's origin

Every board in the file takes the rows, `{prefix}` replaced by its prefix. The board reads
`<name>.kicad_dru` beside the file (a link to the set's rules file) and is written beside it as `<name>.kicad_pcb`,
`.kicad_pro` and `.expected.json`.

Usage:
    boards.py board --check [TESTBOARD.toml...]   the data, without KiCad: schema, every rule name in the rules file
                                                  and every rule with a row, expected.json as the rows give it; with
                                                  no file, every tracked */test/testboard.toml in the git repository
                                                  (none found fails)
    boards.py board TESTBOARD.toml...             write the boards (KiCad's Python: $KICAD_PYTHON, else KiCad.app's)
    boards.py test TESTBOARD.toml...              regenerate each board in a temporary folder, compare it byte for
                                                  byte with the committed files, and run its DRC check (drctest.py:
                                                  every rule fires as expected, nothing else does; kicad-cli)
    boards.py test BOARD.kicad_pcb...             only the DRC check of each board (a product's rules test board, built
                                                  by its own script): its .kicad_dru and .expected.json beside it

Exit status: 0 current and passing, 1 invalid data, a stale board or a failed check, 2 usage error.
Python 3.11 or later; the board builder (boardbuild.py) runs under KiCad's Python.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.append(os.path.join(HERE, "..", "..", "..", "core", "kicad"))
import kicadcli  # noqa: E402  the one KiCad locator (HL-11)

SCHEMA = "opendap.dru-testboard/v1"
PASS_EDGE = 50.0  # testboard.py's PASS_EDGE: the pass column starts here (a test checks they agree)
MIL = 0.0254
OUTPUTS = (".kicad_pcb", ".kicad_pro", ".expected.json")
# TestBoard's fixtures and the arguments each takes after the rule name (testboard.py).
FIXTURES = {
    "track_width": {"layer"}, "track_clearance": {"layer", "width"}, "bga_pad_to_track": {"pad", "width"},
    "bga_pad_size": {"limit"}, "pad_size_pth": {"limit", "drill"}, "via_drill": {"ring", "vtype", "layers"},
    "via_ring": {"drill", "vtype", "layers"}, "via_diameter": {"drill"}, "via_hole_to_hole": {"drill", "diameter"},
    "hole_to_copper": {"layer", "hole", "width"}, "edge_clearance": {"width"}, "silk_thickness": {"height"},
    "silk_height": {"thickness"}, "disallowed_via": {"vtype", "layers", "drill", "diameter"}, "mask_web": {"pad"},
}
SHAPES = {
    "text": {"at", "layer", "height", "thickness", "text", "width", "angle", "italic", "mirrored"},
    "line": {"from", "to", "width", "layer"},
    "track": {"from", "to", "width", "layer", "net", "net_prefix"},
    "via": {"at", "drill", "diameter", "vtype", "layers", "net", "net_prefix"},
    "footprint": {"at", "attr", "pads", "courtyard"},
    "rule_area": {"name", "from", "to"},
}
LAYERS = {"F.Cu", "B.Cu", "F.SilkS", "B.SilkS", "F.CrtYd", "B.CrtYd"} | {f"In{i}.Cu" for i in range(1, 31)}
VTYPES = {"through", "microvia", "blind_buried"}


class BoardError(ValueError):
    """Invalid test-board data: the message names the file and what is wrong."""


def _number(v, where, values=None):
    if isinstance(v, dict) and set(v) == {"mil"} and isinstance(v["mil"], (int, float)):
        return v["mil"] * MIL
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return v
    if isinstance(v, str) and values is not None:
        if v not in values:
            raise BoardError(f"{where}: unknown value '{v}'")
        return v
    raise BoardError(f"{where}: {v!r} is not a number")


def _layer(v, where):
    if v not in LAYERS:
        raise BoardError(f"{where}: unknown layer '{v}'")
    return v


def _fixture_row(row, where, values):
    args = {k: v for k, v in row.items() if k not in ("kind", "name")}
    extra = set(args) - FIXTURES[row["kind"]]
    if extra:
        raise BoardError(f"{where}: {row['kind']} takes no {', '.join(sorted(extra))}")
    for k, v in args.items():
        if k == "layer":
            _layer(v, where)
        elif k == "layers":
            if not (isinstance(v, list) and len(v) == 2):
                raise BoardError(f"{where}: layers is a pair of layer names")
            for x in v:
                _layer(x, where)
        elif k == "vtype":
            if v not in VTYPES:
                raise BoardError(f"{where}: unknown via type '{v}'")
        else:
            args[k] = _number(v, where, values)
    return {"kind": row["kind"], "name": row["name"], "args": args}


def _point(v, where):
    if not (isinstance(v, list) and len(v) == 2):
        raise BoardError(f"{where}: a point is [dx, dy]")
    return [_number(x, where) for x in v]


def _shape(s, where):
    kind = s.get("shape")
    if kind not in SHAPES:
        raise BoardError(f"{where}: unknown shape '{kind}'")
    extra = set(s) - SHAPES[kind] - {"shape"}
    if extra:
        raise BoardError(f"{where}: a {kind} takes no {', '.join(sorted(extra))}")
    for k in ("at", "from", "to"):
        if k in s:
            _point(s[k], where)
    if "layer" in s:
        _layer(s["layer"], where)
    if kind == "footprint":
        if s.get("attr") not in ("smd", "pth"):
            raise BoardError(f"{where}: a footprint's attr is smd or pth")
        for pad in s.get("pads", []):
            if set(pad) - {"at", "size", "kind", "drill", "bga", "net", "net_prefix"}:
                raise BoardError(f"{where}: a pad takes at, size, kind, drill, bga, net, net_prefix")
            _point(pad["at"], where)
        if "courtyard" in s:
            for p in s["courtyard"]:
                _point(p, where)
    return s


def _draw_row(row, where):
    extra = set(row) - {"kind", "label", "rule", "check", "count", "extra", "fail", "pass"}
    if extra:
        raise BoardError(f"{where}: a draw row takes no {', '.join(sorted(extra))}")
    out = {k: row[k] for k in ("label", "rule", "check", "count", "extra") if k in row}
    out["kind"] = "draw"
    out.setdefault("label", row.get("rule", ""))
    if not out["label"]:
        raise BoardError(f"{where}: a draw row needs a label or a rule")
    for side in ("fail", "pass"):
        out[side] = [_shape(s, f"{where} {side}") for s in row.get(side, [])]
    return out


def _sub(v, prefix):
    if isinstance(v, str):
        return v.replace("{prefix}", prefix)
    if isinstance(v, dict):
        return {k: _sub(x, prefix) for k, x in v.items()}
    if isinstance(v, list):
        return [_sub(x, prefix) for x in v]
    return v


def _values(table, where):
    for name, v in table.items():
        ok = isinstance(v, dict) and (("rule" in v and "constraint" in v and set(v) <= {"rule", "constraint", "offset"})
                                      or ("value" in v and set(v) <= {"value", "scale", "offset"}))
        if not ok:
            raise BoardError(f"{where} [values] {name}: {{rule, constraint, offset?}} or {{value, scale?, offset?}}")
        if "value" in v and v["value"] not in table:
            raise BoardError(f"{where} [values] {name}: unknown value '{v['value']}'")
    return table


def _board(b, data, path):
    where = f"{path} board {b.get('name')!r}"
    if not isinstance(b.get("name"), str) or not isinstance(b.get("copper_layers"), int):
        raise BoardError(f"{where}: a board needs name and copper_layers")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", b["name"]):
        raise BoardError(f"{where}: a board's name is a file stem (letters, digits, '.', '_', '-')")
    extra = set(b) - {"name", "prefix", "copper_layers", "mask_expansion", "mask_min_web", "net_classes"}
    if extra:
        raise BoardError(f"{where}: a board takes no {', '.join(sorted(extra))}")
    prefix = b.get("prefix", "")
    values = _values(_sub(data.get("values", {}), prefix), path)
    rows = []
    for i, row in enumerate(_sub(data.get("row", []), prefix), 1):
        w = f"{path} row {i}"
        kind = row.get("kind")
        if kind == "draw":
            rows.append(_draw_row(row, w))
        elif kind in FIXTURES:
            if not isinstance(row.get("name"), str):
                raise BoardError(f"{w}: a {kind} row needs a name")
            rows.append(_fixture_row(row, w, values))
        else:
            raise BoardError(f"{w}: unknown kind '{kind}'")
    out = {"name": b["name"], "copper_layers": b["copper_layers"], "values": values, "rows": rows,
           "net_classes": b.get("net_classes", []), "folder": os.path.dirname(os.path.abspath(path))}
    for k in ("mask_expansion", "mask_min_web"):
        out[k] = _number(b.get(k, 0.0), where)
    return out


def load(path):
    """The boards of a testboard.toml, validated, each with its rows and values ({prefix} replaced)."""
    try:
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
    except OSError as e:
        raise BoardError(f"{path}: cannot read: {e.strerror}") from None
    except tomllib.TOMLDecodeError as e:
        raise BoardError(f"{path}: {e}") from None
    if data.get("schema") != SCHEMA:
        raise BoardError(f"{path}: schema {data.get('schema')!r}, expected {SCHEMA!r}")
    if not data.get("board"):
        raise BoardError(f"{path}: no [[board]]")
    return [_board(b, data, path) for b in data["board"]]


def expected(board):
    """The expected.json the rows give: each fixture row fires its rule once (mask_web: the Board Setup check),
    a draw row its rule and check `count` times plus its `extra` rules."""
    rules, checks = {}, {}
    for row in board["rows"]:
        if row["kind"] == "mask_web":
            checks["solder_mask_bridge"] = checks.get("solder_mask_bridge", 0) + 1
        elif row["kind"] != "draw":
            rules[row["name"]] = rules.get(row["name"], 0) + 1
        else:
            n = row.get("count", 1)
            if row.get("rule"):
                rules[row["rule"]] = rules.get(row["rule"], 0) + n
            if row.get("check"):
                checks[row["check"]] = checks.get(row["check"], 0) + n
            for name, k in row.get("extra", {}).items():
                rules[name] = rules.get(name, 0) + k
    return {"board_setup_checks": checks, "pass_column_starts_at_mm": PASS_EDGE, "rules": rules}


def rule_names(dru):
    with open(dru, encoding="utf-8") as fh:
        return [m.group(1) for line in fh for m in [re.match(r'\s*\(rule\s+"([^"]+)"', line)] if m]


def findings(board, written=False):
    """What is wrong with one board's data against its rules file and, unless the board is about to be written,
    its committed expected.json."""
    out, folder, name = [], board["folder"], board["name"]
    dru = os.path.join(folder, name + ".kicad_dru")
    if not os.path.exists(dru):
        return [f"{dru}: missing (a link to the set's rules file)"]
    names = set(rule_names(dru))
    want = expected(board)
    used = set(want["rules"]) | {v["rule"] for v in board["values"].values() if "rule" in v}
    out += [f"{name}: rule '{n}' is not in {name}.kicad_dru" for n in sorted(used - names)]
    out += [f"{name}: rule '{n}' has no row" for n in sorted(names - set(want["rules"]))]
    if written:
        return out
    path = os.path.join(folder, name + ".expected.json")
    try:
        with open(path, encoding="utf-8") as fh:
            have = json.load(fh)
    except (OSError, ValueError):
        have = None
    if have != want:
        out.append(f"{path}: not what the rows give (odw dru board writes it)")
    return out


def tracked():
    root = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True).stdout.strip()
    files = subprocess.run(["git", "ls-files", "-z", "*/test/testboard.toml"], cwd=root or ".",
                           capture_output=True, text=True).stdout.split("\0")
    return [os.path.join(root, f) for f in files if f]


def kicad_python():
    return os.environ.get("KICAD_PYTHON") or os.path.join(
        kicadcli.app(), "Contents", "Frameworks", "Python.framework", "Versions", "Current", "bin", "python3")


def build(boards, out_dir):
    """Write the boards of one testboard.toml into out_dir with KiCad's Python, in one process and in file order
    (boardbuild.py reads them as JSON; a board's seeded UUIDs depend on what the process built before it)."""
    specs = [dict(b, dru=os.path.join(b["folder"], b["name"] + ".kicad_dru"), out=out_dir) for b in boards]
    r = subprocess.run([kicad_python(), os.path.join(HERE, "boardbuild.py")], input=json.dumps(specs),
                       capture_output=True, text=True)
    if r.returncode:
        raise BoardError(f"{', '.join(b['name'] for b in boards)}: the board builder failed: {r.stderr.strip()}")


def cmd_board(args):
    check = "--check" in args
    paths = [a for a in args if a != "--check"]
    if not paths and not check:
        return usage()
    bad = []
    if not paths:
        paths = tracked()
        if not paths:
            print("odw dru: error data.missing: no testboard.toml found (no tracked */test/testboard.toml in this "
                  "repository)\n  fix: name the files, or check where the rule sets' test/ folders went",
                  file=sys.stderr)
            return 1
    for path in paths:
        try:
            boards = load(path)
            found = [f for b in boards for f in findings(b, written=not check)]
            bad += found
            if not check and not found:
                build(boards, boards[0]["folder"])
                for b in boards:
                    print(os.path.join(b["folder"], b["name"] + ".kicad_pcb"))
        except BoardError as e:
            bad.append(str(e))
    for b in bad:
        print(b, file=sys.stderr)
    return 1 if bad else 0


def compare(boards, tmp):
    """Each board's committed files against the fresh ones in tmp: (lines to print, findings)."""
    lines, bad = [], []
    for b in boards:
        for ext in OUTPUTS:
            f = b["name"] + ext
            mine, fresh = os.path.join(b["folder"], f), os.path.join(tmp, f)
            same = os.path.exists(mine) and open(mine, "rb").read() == open(fresh, "rb").read()
            lines.append(f"{f}: {'current' if same else 'out of date (odw dru board writes it)'}")
            bad += [] if same else [f"{f}: out of date"]
    return lines, bad


def cmd_test(args):
    if not args:
        return usage()
    import drctest
    if all(a.endswith(".kicad_pcb") for a in args):
        return 0 if all([drctest.check(p) for p in args]) else 1
    bad, pcbs = [], []
    for path in args:
        try:
            boards = load(path)
            bad += [f for b in boards for f in findings(b)]
            tmp = tempfile.mkdtemp()
            try:
                build(boards, tmp)
                lines, stale = compare(boards, tmp)
            finally:
                shutil.rmtree(tmp)
            print("\n".join(lines))
            bad += stale
            pcbs += [os.path.join(b["folder"], b["name"] + ".kicad_pcb") for b in boards]
        except BoardError as e:
            bad.append(str(e))
    results = [drctest.check(p) for p in pcbs]
    for b in bad:
        print(b, file=sys.stderr)
    return 0 if not bad and all(results) else 1


def usage():
    print("odw dru: error input.invalid: board [--check] [TESTBOARD.toml...], test TESTBOARD.toml... "
          "or test BOARD.kicad_pcb...\n"
          "  fix: odw dru --help", file=sys.stderr)
    return 2


def main(argv):
    if not argv or argv[0] not in ("board", "test"):
        return usage()
    return (cmd_board if argv[0] == "board" else cmd_test)(argv[1:])


if __name__ == "__main__":
    sys.path.insert(0, HERE)
    sys.exit(main(sys.argv[1:]))
