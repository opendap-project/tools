"""Writing KiCad S-expressions: numbers and strings as KiCad writes them, and write(), the inverse of
sexpr.parse. The schematic generator (electronics/schematic/gen) formats every file it writes with q() and
n(); sexpr.py stays the reader. Python 3.9 (KiCad's)."""
import re

_BARE = re.compile(r'^[^\s()"\\]+$')


def q(s):
    """A quoted string: backslashes, quotes and newlines escaped, as sexpr.parse reads them back."""
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def n(v):
    """A number in KiCad's form: four decimal places at most, no trailing zeros, integers without a point,
    never "-0"."""
    v = round(float(v), 4)
    if v == 0:
        return "0"
    return f"{v:g}" if v != int(v) else str(int(v))


def atom(s):
    """One atom: bare when it reads back as itself, else quoted."""
    return s if _BARE.match(s) else q(s)


def write(node):
    """One S-expression on one line: lists in parentheses, atoms bare or quoted (atom). sexpr.parse(write(x))
    equals x for every tree sexpr.parse returns."""
    if isinstance(node, list):
        return "(" + " ".join(write(c) for c in node) + ")"
    return atom(str(node))
