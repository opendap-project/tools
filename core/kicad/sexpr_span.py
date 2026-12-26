"""S-expression spans in a KiCad file's text: where a list starts and ends, its direct children and their heads, for
tools that edit a file in place and keep every byte they do not change (odw variant's writers, the schematic
generator's library reads). sexpr.py stays the tree reader and sexpr_write.py the formatter. A span is
(start, end, head): text[start] is the list's "(" and end is exclusive. Python 3.9 (KiCad's)."""
import re

_HEAD = re.compile(r"\(([^\s()\"]+)")
_STR_ARG = re.compile(r'\(\S+\s+"((?:[^"\\]|\\.)*)"')


def end(text, start):
    """The end index (exclusive) of the list opening at text[start] == "("; ValueError when it never closes.
    Parentheses inside strings, and escaped quotes in them, do not count."""
    depth, i, n, in_str = 0, start, len(text), False
    while i < n:
        c = text[i]
        if in_str:
            if c == "\\":
                i += 1
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    raise ValueError("unbalanced S-expression")


def children(text, span):
    """(start, end, head) of every list directly inside the list at span ((start, end) or a child's span)."""
    start, stop = span[0], span[1]
    out, i, in_str = [], start + 1, False
    while i < stop - 1:
        c = text[i]
        if in_str:
            if c == "\\":
                i += 1
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c == "(":
            j = end(text, i)
            m = _HEAD.match(text[i:i + 64])
            out.append((i, j, m.group(1) if m else ""))
            i = j
            continue
        i += 1
    return out


def root(text):
    """The span of the file's top-level list."""
    s = text.index("(")
    return (s, end(text, s))


def first(text, span, head):
    """The first direct child of span whose head is `head`, or None."""
    return next((c for c in children(text, span) if c[2] == head), None)


def str_arg(text, span):
    """The list's first argument when it is a quoted string, unescaped (`(name "x")` gives x); None otherwise."""
    m = _STR_ARG.match(text[span[0]:span[1]])
    return m.group(1).replace('\\"', '"').replace("\\\\", "\\") if m else None


def unq(s):
    """A quoted string's body as KiCad means it: \\n is a newline, any other escaped character itself."""
    return re.sub(r"\\(.)", lambda m: "\n" if m.group(1) == "n" else m.group(1), s)
