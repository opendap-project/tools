"""Write a rule set's test boards from their data (HL-20): run by boards.py under KiCad's Python, which reads the board
as a JSON list on stdin (boards.load validated them and replaced {prefix}).

Each row makes the same TestBoard calls, in the same order, as a hand-written make_test_board.py would, so the
seeded UUIDs and the written files are the same: a fixture row calls TestBoard.<kind>(name, ...), a draw row
TestBoard.add_row with a builder that draws its fail or pass shapes at the row's origin. Values are resolved here,
from the rules file: {rule, constraint, offset} is the rule's value plus offset, {value, scale, offset} is
offset + scale * that value.

KiCad's Python (3.9 on macOS, with pcbnew); standard library otherwise.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pcbnew  # noqa: E402
from testboard import TEST_BOARD_IGNORED_CHECKS, TestBoard  # noqa: E402

LAYER = {"F.Cu": pcbnew.F_Cu, "B.Cu": pcbnew.B_Cu, "F.SilkS": pcbnew.F_SilkS, "B.SilkS": pcbnew.B_SilkS,
         "F.CrtYd": pcbnew.F_CrtYd, "B.CrtYd": pcbnew.B_CrtYd}
LAYER.update({"In%d.Cu" % i: getattr(pcbnew, "In%d_Cu" % i) for i in range(1, 31) if hasattr(pcbnew, "In%d_Cu" % i)})
VTYPE = {k: getattr(pcbnew, v) for k, v in (("through", "VIATYPE_THROUGH"), ("microvia", "VIATYPE_MICROVIA"),
                                           ("blind_buried", "VIATYPE_BLIND_BURIED")) if hasattr(pcbnew, v)}
ATTR = {"smd": pcbnew.FP_SMD, "pth": pcbnew.FP_THROUGH_HOLE}


def values(tb, table):
    cache = {}

    def get(name):
        if name not in cache:
            v = table[name]
            if "rule" in v:
                r = tb.rule(v["rule"]).value(v["constraint"])
                if "offset" in v:
                    r = r + v["offset"]
            else:
                r = get(v["value"])
                if "scale" in v:
                    r = v["scale"] * r
                if "offset" in v:
                    r = v["offset"] + r
            cache[name] = r
        return cache[name]
    return get


def fixture_args(args, get):
    out = {}
    for k, v in args.items():
        if k == "layer":
            out[k] = LAYER[v]
        elif k == "layers":
            out[k] = tuple(LAYER[x] for x in v)
        elif k == "vtype":
            out[k] = VTYPE[v]
        else:
            out[k] = get(v) if isinstance(v, str) else v
    return out


def courtyard(fp, x1, y1, x2, y2):
    s = pcbnew.PCB_SHAPE(fp)
    s.SetShape(pcbnew.SHAPE_T_RECT)
    s.SetStart(pcbnew.VECTOR2I(pcbnew.FromMM(x1), pcbnew.FromMM(y1)))
    s.SetEnd(pcbnew.VECTOR2I(pcbnew.FromMM(x2), pcbnew.FromMM(y2)))
    s.SetWidth(pcbnew.FromMM(0.05))
    s.SetLayer(pcbnew.F_CrtYd)
    fp.Add(s)


def draw(tb, shapes, x, y):
    """Draw one side of a draw row at (x, y); a net key names one net within this side."""
    nets = {}

    def net(s):
        k = s.get("net")
        if k is None:
            return None
        if k not in nets:
            nets[k] = tb._net(s.get("net_prefix", "N"))
        return nets[k]

    for s in shapes:
        kind = s["shape"]
        if kind == "text":
            kw = {k: s[k] for k in ("text", "width", "angle", "italic", "mirrored") if k in s}
            tb._text(x + s["at"][0], y + s["at"][1], LAYER[s["layer"]], s["height"], s["thickness"], **kw)
        elif kind == "line":
            layer = LAYER[s["layer"]] if "layer" in s else None
            tb._silk_line(x + s["from"][0], y + s["from"][1], x + s["to"][0], y + s["to"][1], s["width"], layer)
        elif kind == "track":
            tb._track(x + s["from"][0], y + s["from"][1], x + s["to"][0], y + s["to"][1], s["width"],
                      LAYER[s["layer"]], net(s))
        elif kind == "via":
            layers = tuple(LAYER[v] for v in s["layers"]) if "layers" in s else None
            tb._via(x + s["at"][0], y + s["at"][1], s["drill"], s["diameter"], VTYPE.get(s.get("vtype")), layers,
                    net(s))
        elif kind == "footprint":
            fp = tb._footprint(x + s["at"][0], y + s["at"][1], ATTR[s["attr"]])
            for p in s.get("pads", []):
                tb._pad(fp, x + p["at"][0], y + p["at"][1], p["size"], kind=p.get("kind", "smd"),
                        drill=p.get("drill", 0.0), bga=p.get("bga", False), net=net(p))
            if "courtyard" in s:
                (x1, y1), (x2, y2) = s["courtyard"]
                courtyard(fp, x + x1, y + y1, x + x2, y + y2)
        elif kind == "rule_area":
            tb._rule_area(s["name"], x + s["from"][0], y + s["from"][1], x + s["to"][0], y + s["to"][1])


def build(spec):
    tb = TestBoard(spec["name"], spec["dru"], copper_layers=spec["copper_layers"],
                   mask_expansion=spec["mask_expansion"], mask_min_web=spec["mask_min_web"])
    for name, pattern in spec["net_classes"]:
        tb.add_net_class(name, pattern)
    get = values(tb, spec["values"])
    for row in spec["rows"]:
        if row["kind"] != "draw":
            getattr(tb, row["kind"])(row["name"], **fixture_args(row["args"], get))
            continue

        def builder(x, y, fail, row=row):
            draw(tb, row["fail"] if fail else row["pass"], x, y)
        tb.add_row(row["label"], builder, row.get("rule"), row.get("check"), row.get("count", 1))
        for name, n in row.get("extra", {}).items():
            tb.expected_rules[name] = tb.expected_rules.get(name, 0) + n
    return tb.save(spec["out"], ignore_checks=TEST_BOARD_IGNORED_CHECKS)


if __name__ == "__main__":
    # every board of one testboard.toml in one process, in file order, as one make_test_board.py built them:
    # KiCad draws UUIDs while it sets itself up in a fresh process, so a board's UUIDs depend on what ran before it
    for spec in json.load(sys.stdin):
        print(build(spec))
