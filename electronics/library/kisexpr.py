"""S-expression writing for kigen.py (KiCad symbol and footprint files): atoms, numbers, nesting and the
graphic items both kinds of file share."""

from __future__ import annotations

GENERATOR = "opendap-kigen"


class Sym(str):
    """An unquoted s-expression atom."""


def num(v: float) -> Sym:
    v = round(float(v), 6)
    if v == 0:
        v = 0.0
    s = ("%.6f" % v).rstrip("0").rstrip(".")
    return Sym(s if s not in ("-0", "") else "0")


def q(s: str) -> str:
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def dump(node, depth=0) -> str:
    if not isinstance(node, list):
        if isinstance(node, Sym):
            return str(node)
        if isinstance(node, bool):
            return "yes" if node else "no"
        if isinstance(node, (int, float)):
            return str(num(node))
        return q(node)
    if all(not isinstance(c, list) for c in node):
        return "(" + " ".join(dump(c) for c in node) + ")"
    head = [c for c in node if not isinstance(c, list)]
    out = "(" + " ".join(dump(c) for c in head)
    for c in node:
        if isinstance(c, list):
            out += "\n" + "\t" * (depth + 1) + dump(c, depth + 1)
    return out + "\n" + "\t" * depth + ")"


def S(*items):
    return [Sym(items[0])] + list(items[1:])


def font(size, thick):
    return S("effects", S("font", S("size", num(size), num(size)), S("thickness", num(thick))))


def line(a, b, layer, w):
    return S("fp_line", S("start", num(a[0]), num(a[1])), S("end", num(b[0]), num(b[1])),
             S("stroke", S("width", num(w)), S("type", Sym("solid"))), S("layer", layer))


def poly(pts, layer, w, fill):
    return S("fp_poly", S("pts", *[S("xy", num(x), num(y)) for x, y in pts]),
             S("stroke", S("width", num(w)), S("type", Sym("solid"))),
             S("fill", Sym("yes" if fill else "no")), S("layer", layer))


def rect(b, layer, w):
    return S("fp_rect", S("start", num(b[0]), num(b[1])), S("end", num(b[2]), num(b[3])),
             S("stroke", S("width", num(w)), S("type", Sym("solid"))), S("fill", Sym("no")),
             S("layer", layer))
