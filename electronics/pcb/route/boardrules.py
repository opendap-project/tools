"""The board's own rules for the router (Python 3.9, standard library): what KiCad's DRC will hold a track to.

KiCad's Specctra export carries each net class's width and clearance from the project and nothing of the board's
custom rules, so a route that follows the profile alone can fail DRC: a track under a .kicad_dru width, a class
clearance the profile did not repeat, copper against the outline. load() reads BOARD's .kicad_pro (required: without
it KiCad exports every net as kicad_default) and .kicad_dru (optional) beside it; floor() gives the width and
clearance a track of given net classes on a layer must keep; the edge clearance is the largest of the project's
copper-to-edge minimum and the rules that set copper-to-Edge.Cuts clearance.

The .kicad_dru is read as KiCad does for a track: in file order, the last rule whose layer and condition match sets
each constraint, and the board minimums are floors under it. A condition is evaluated for a track outside every
rule area (intersectsArea is false) that may be one side of a coupled pair; a rule whose condition needs something a
class-level answer cannot know (a net name, the other item of a pair) does not set the floor and is listed in
`skipped` when no pass can read it.
"""

# SPDX-FileCopyrightText: 2026 The OpenDAP Project
# SPDX-License-Identifier: GPL-3.0-or-later

import fnmatch
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.append(os.path.join(HERE, "..", "..", "..", "core", "kicad"))
import sexpr  # noqa: E402

OUTER = ("F.Cu", "B.Cu")
ROUTING = ("track_width", "clearance", "edge_clearance")   # the constraints a route can break


class BoardRulesError(Exception):
    pass


class Unsupported(Exception):
    """A condition the class-level evaluation cannot decide."""


# ---------------------------------------------------------------- condition language

_TOK = re.compile(r"\s*(?:(&&|\|\||==|!=|!|\(|\)|,)|'([^']*)'|([A-Za-z_][A-Za-z0-9_.]*))")


def _tokens(text):
    out, pos = [], 0
    while pos < len(text):
        if not text[pos:].strip():
            break
        m = _TOK.match(text, pos)
        if not m:
            raise Unsupported("unreadable condition at %r" % text[pos:pos + 20])
        pos = m.end()
        if m.group(1):
            out.append(("op", m.group(1)))
        elif m.group(2) is not None:
            out.append(("str", m.group(2)))
        else:
            out.append(("id", m.group(3)))
    return out


def _match(pattern, names):
    return any(fnmatch.fnmatchcase(n, pattern) for n in names)


class _Eval:
    """Recursive descent over || && ! ( ) == != and calls, with short-circuit (an undecidable term behind a
    decided one is never read)."""

    def __init__(self, text, ctx):
        self.t, self.i, self.ctx = _tokens(text), 0, ctx

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else (None, None)

    def take(self, want=None):
        tok = self.peek()
        if want is not None and tok[1] != want:
            raise Unsupported("expected %s" % want)
        self.i += 1
        return tok

    def expr(self, live=True):
        v = self.conj(live)
        while self.peek() == ("op", "||"):
            self.take()
            w = self.conj(live and not v)
            v = v or w
        return v

    def conj(self, live):
        v = self.unary(live)
        while self.peek() == ("op", "&&"):
            self.take()
            w = self.unary(live and v)
            v = v and w
        return v

    def unary(self, live):
        if self.peek() == ("op", "!"):
            self.take()
            return not self.unary(live)
        if self.peek() == ("op", "("):
            self.take()
            v = self.expr(live)
            self.take(")")
            return v
        return self.compare(live)

    def compare(self, live):
        kind, left = self.take()
        if kind != "id":
            raise Unsupported("a condition term must be a property or a call")
        args = None
        if self.peek() == ("op", "("):
            self.take()
            args = []
            while self.peek() != ("op", ")"):
                k, a = self.take()
                if k == "str":
                    args.append(a)
                elif a != ",":
                    raise Unsupported("call arguments are strings")
            self.take(")")
        op, rkind, right = None, None, None
        if self.peek()[1] in ("==", "!="):
            op = self.take()[1]
            rkind, right = self.take()
            if rkind not in ("str", "id"):
                raise Unsupported("a comparison takes a string or a property")
        if not live:
            return False
        if args is not None:
            return self.call(left, args)
        if op is None:
            raise Unsupported("a bare property %s" % left)
        eq = self.prop_eq(left, right) if rkind == "str" else self.ids_eq(left, right)
        return eq if op == "==" else not eq

    def call(self, name, args):
        item = self.item(name)
        fn = name.split(".", 1)[1]
        if fn == "hasNetclass":
            return _match(args[0], item["classes"])
        if fn in ("intersectsArea", "insideArea", "enclosedByArea", "memberOfFootprint", "memberOfGroup"):
            return False
        if fn == "isCoupledDiffPair":
            return item["Type"] in ("Track", "Arc")
        raise Unsupported(name)

    def item(self, name):
        side = name.split(".", 1)[0]
        item = self.ctx.get(side)
        if side not in ("A", "B") or item is None:
            raise Unsupported(name)
        return item

    def prop(self, name):
        item, key = self.item(name), name.split(".", 1)[1]
        if key == "NetClass":
            return item["classes"] + [",".join(item["classes"])]
        if key == "Parent":
            raise Unsupported(name)
        if key not in item:
            raise Unsupported(name)
        return [item[key]]

    def prop_eq(self, name, value):
        return any(fnmatch.fnmatchcase(v, value) for v in self.prop(name))

    def ids_eq(self, left, right):
        if {left, right} == {"A.Parent", "B.Parent"}:
            return False             # a floor is about two items of different parts
        raise Unsupported("%s == %s" % (left, right))


def track(classes, layer, net="SIG"):
    """A track item for evaluate(): its net classes in priority order, its layer and net."""
    return {"Type": "Track", "classes": list(classes), "Layer": layer, "NetName": net, "Via_Type": "",
            "Fabrication_Property": ""}


def evaluate(condition, ctx):
    """True when a condition holds for items ctx {A: item[, B: item]} (track() builds one; a B the condition
    reads and ctx lacks is Unsupported)."""
    e = _Eval(condition, ctx)
    v = e.expr()
    if e.i != len(e.t):
        raise Unsupported("trailing tokens")
    return v


# ---------------------------------------------------------------- the rules file

def _mm(text):
    m = re.fullmatch(r"(-?[0-9.]+)\s*(mm|mil|um)?", text)
    if not m:
        raise BoardRulesError("unreadable value %r" % text)
    v = float(m.group(1))
    return v * {"mil": 0.0254, "um": 0.001}.get(m.group(2), 1.0)


def parse_dru(text):
    """[{name, layer, condition, constraints: {type: min mm}}] in file order."""
    body = "\n".join(l for l in text.splitlines() if not l.strip().startswith("#"))
    tree = sexpr.parse("(dru\n%s\n)" % body)
    out = []
    for r in sexpr.kids(tree, "rule"):
        layer = sexpr.val(r, "layer")
        cond = sexpr.val(r, "condition")
        cons = {}
        for c in sexpr.kids(r, "constraint"):
            lo = sexpr.kid(c, "min")
            if lo is not None:
                cons[c[1]] = _mm(lo[1])
        out.append({"name": r[1], "layer": layer, "condition": cond, "constraints": cons})
    return out


def _on_layer(rule_layer, layer):
    if rule_layer is None:
        return True
    if rule_layer == "outer":
        return layer in OUTER
    if rule_layer == "inner":
        return layer not in OUTER
    return fnmatch.fnmatchcase(layer, rule_layer)


def _holds(rule, ctx):
    if not rule["condition"]:
        return True
    try:
        return evaluate(rule["condition"], ctx)
    except Unsupported:
        return False


def _others(classes, layer):
    """The items a track's clearance is held against: a track of its own classes, any other signal track, and a
    pad of each (another part's)."""
    own, other = track(classes, layer), track(["Default"], layer)
    return [own, other, dict(own, Type="Pad"), dict(other, Type="Pad")]


EDGE = {"Type": "Shape", "Layer": "Edge.Cuts", "classes": [], "NetName": ""}


def load(board_path):
    """The board's rules from the .kicad_pro and .kicad_dru beside BOARD (same stem)."""
    stem = os.path.splitext(board_path)[0]
    pro_path, dru_path = stem + ".kicad_pro", stem + ".kicad_dru"
    if not os.path.exists(pro_path):
        raise BoardRulesError("%s is not beside the board: without it KiCad exports every net in kicad_default, "
                              "with no class widths or clearances" % os.path.basename(pro_path))
    with open(pro_path) as fh:
        pro = json.load(fh)
    lims = pro.get("board", {}).get("design_settings", {}).get("rules", {})
    classes = pro.get("net_settings", {}).get("classes", [])
    rules = []
    if os.path.exists(dru_path):
        with open(dru_path) as fh:
            rules = parse_dru(fh.read())
    r = {"min_track_width_mm": float(lims.get("min_track_width", 0.0)),
         "min_clearance_mm": float(lims.get("min_clearance", 0.0)),
         "class_names": [c["name"] for c in classes],
         "class_clearance_mm": {c["name"]: float(c["clearance"]) for c in classes if c.get("clearance") is not None},
         "rules": rules}
    edge = float(lims.get("min_copper_edge_clearance", 0.0))
    a = track(["Default"], "F.Cu")
    skipped = []
    for rule in rules:
        cond = rule["condition"] or "A.Type == 'Track'"
        readable = False
        for ctx in [{"A": a}, {"A": a, "B": EDGE}] + [{"A": a, "B": b} for b in _others(["Default"], "F.Cu")]:
            try:
                evaluate(cond, ctx)
                readable = True
            except Unsupported:
                pass
        if not readable and set(rule["constraints"]) & set(ROUTING):
            skipped.append({"rule": rule["name"], "condition": rule["condition"]})
        cons = rule["constraints"]
        if "edge_clearance" in cons and _holds(rule, {"A": a}):
            edge = max(edge, cons["edge_clearance"])
        if "clearance" in cons and _edge_only(rule):
            edge = max(edge, cons["clearance"])
    r["edge_clearance_mm"] = edge
    r["skipped"] = skipped
    return r


def _edge_only(rule):
    """A conditional clearance rule that holds against the board outline and not against copper."""
    if not rule["condition"]:
        return False
    a = track(["Default"], "F.Cu")
    return _holds(rule, {"A": a, "B": EDGE}) and not any(_holds(rule, {"A": a, "B": b})
                                                        for b in _others(["Default"], "F.Cu"))


def floor(r, classes, layer):
    """(width, clearance) in mm a track of these KiCad net classes (priority order) must keep on a layer: the
    width from the last matching track_width rule, the clearance the largest any other item (_others) holds it to,
    each from the last matching rule, else the class's own clearance."""
    a = track(classes, layer)
    width = None
    for rule in r["rules"]:
        if _on_layer(rule["layer"], layer) and "track_width" in rule["constraints"] and _holds(rule, {"A": a}):
            width = rule["constraints"]["track_width"]
    own = [r["class_clearance_mm"][c] for c in classes if c in r["class_clearance_mm"]]
    base = own[0] if own else r["class_clearance_mm"].get("Default", 0.0)
    clr = 0.0
    for b in _others(classes, layer):
        got = None
        for rule in r["rules"]:
            if (_on_layer(rule["layer"], layer) and "clearance" in rule["constraints"] and not _edge_only(rule)
                    and (_holds(rule, {"A": a, "B": b}) or _holds(rule, {"A": b, "B": a}))):
                got = rule["constraints"]["clearance"]
        clr = max(clr, base if got is None else got)
    return max(r["min_track_width_mm"], width or 0.0), max(r["min_clearance_mm"], clr)


def summary(r):
    """The header line of a run: the floor a Default track on F.Cu routes at (floor(), so the .kicad_dru rules
    count, not only the .kicad_pro minimums), the copper-to-outline clearance and the rules read."""
    w, c = floor(r, ["Default"], "F.Cu")
    return ("board rules: a Default track on F.Cu >= %g mm wide, >= %g mm from other copper, copper to edge %g mm; "
            "%d .kicad_dru rules, %d not read by the router" % (round(w, 4), round(c, 4), r["edge_clearance_mm"],
                                                                len(r["rules"]), len(r["skipped"])))


def unread_errors(r, allowed):
    """What stops a route over the unread rules: each routing rule no pass reads and `allowed` ({rule: reason},
    the profile's reviewed [[unread_rule]] list) does not name, and each allowed rule that is no longer unread."""
    names = [u["rule"] for u in r["skipped"]]
    errs = ["the router cannot read rule '%s' (condition: %s): KiCad's DRC alone holds it; review it and name it "
            "in the profile's [[unread_rule]] with the reason" % (u["rule"], u["condition"])
            for u in r["skipped"] if u["rule"] not in allowed]
    errs += ["[[unread_rule]] '%s' is not an unread routing rule of this board: remove it" % n
             for n in allowed if n not in names]
    return errs
