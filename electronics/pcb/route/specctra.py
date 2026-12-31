"""Specctra DSN and SES files as nested lists: parse, find children, write back (Python 3.9, standard library).

Specctra quotes with the character its `(parser (string_quote X))` names (KiCad and Freerouting use `"`), and has
no escapes inside a quoted token. A parsed quoted token is a Quoted string, so writing a file back quotes exactly
the tokens that were quoted, and a new token that needs quotes (a space, a bracket, a quote) gets them.
"""

# SPDX-FileCopyrightText: 2026 The OpenDAP Project
# SPDX-License-Identifier: GPL-3.0-or-later


class Quoted(str):
    """A token that was quoted in the file."""


def parse(text):
    """The first form of a DSN or SES text as nested lists of str (Quoted for quoted tokens)."""
    stack, cur, i, n = [], [], 0, len(text)
    quote_next = False
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
        elif quote_next:
            # The character after `string_quote` is the quote character itself, as an atom.
            cur.append(c)
            quote_next = False
            i += 1
        elif c == "(":
            stack.append(cur)
            cur = []
            i += 1
        elif c == ")":
            if not stack:
                raise ValueError("unbalanced ')' at offset %d" % i)
            done, cur = cur, stack.pop()
            cur.append(done)
            i += 1
        elif c == '"':
            j = text.find('"', i + 1)
            if j < 0:
                raise ValueError("unterminated quoted token at offset %d" % i)
            cur.append(Quoted(text[i + 1:j]))
            i = j + 1
        else:
            j = i
            while j < n and not text[j].isspace() and text[j] not in '()"':
                j += 1
            tok = text[i:j]
            cur.append(tok)
            quote_next = tok == "string_quote" and len(cur) == 1
            i = j
    if stack:
        raise ValueError("unbalanced '(' at end of input")
    return cur[0] if cur else []


def kids(node, head):
    """Every child form of node whose head is head."""
    return [k for k in node[1:] if isinstance(k, list) and k and k[0] == head]


def kid(node, head):
    """The first child form whose head is head, or None."""
    for k in node[1:]:
        if isinstance(k, list) and k and k[0] == head:
            return k
    return None


def _token(t):
    if isinstance(t, Quoted) or (t and any(ch.isspace() or ch in '()"' for ch in t)) or t == "":
        return '"%s"' % t
    return t


def dump(node, indent=0):
    """Write a form back: one child form per line, atoms on their parent's line."""
    pad = "  " * indent
    if not isinstance(node, list):
        return pad + _token(node)
    if node and node[0] == "string_quote":
        return pad + "(string_quote %s)" % node[1]
    atoms, forms = [], []
    for k in node:
        (forms if isinstance(k, list) else atoms).append(k)
    head = " ".join(_token(a) for a in atoms)
    if not forms:
        return "%s(%s)" % (pad, head)
    # Keep atoms that follow forms (rare in DSN) in order by writing every child on its own line.
    if any(isinstance(node[i], list) and not isinstance(node[i + 1], list) for i in range(len(node) - 1)):
        lines = [pad + "(" + _token(node[0])]
        lines += [dump(k, indent + 1) for k in node[1:]]
        return "\n".join(lines) + ")"
    lines = [pad + "(" + head]
    lines += [dump(k, indent + 1) for k in forms]
    return "\n".join(lines) + ")"
