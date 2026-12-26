"""The engine's one S-expression import: core/kicad/sexpr.py reads (parse, kids, kid, val) and
core/kicad/sexpr_write.py formats (q, n). Both are loaded from their files under private names, never through
sys.path, so a board plugin's own modules of the same name (sexpr, kicadcli) are neither shadowed nor shadow
them. balanced() finds one form's end in a library file's text, which the reader has no call for."""

from __future__ import annotations

import importlib.util
import os

CORE_KICAD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "core", "kicad")


def _load(name):
    spec = importlib.util.spec_from_file_location(f"_odw_core_kicad_{name}", os.path.join(CORE_KICAD, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_reader = _load("sexpr")
_writer = _load("sexpr_write")
parse, kids, kid, val = _reader.parse, _reader.kids, _reader.kid, _reader.val
q, n = _writer.q, _writer.n


def balanced(text, start):
    """Return the end index (exclusive) of the S-expression that opens at text[start]."""
    depth, i, instr = 0, start, False
    while i < len(text):
        c = text[i]
        if instr:
            if c == "\\":
                i += 1
            elif c == '"':
                instr = False
        elif c == '"':
            instr = True
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    raise ValueError("unbalanced S-expression")
