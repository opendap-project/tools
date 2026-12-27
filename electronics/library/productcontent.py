"""Product content a library's data must not carry: BOM lines and versions, product ADRs, the T1's use of a part,
a BOM's chosen alternative, a read of a board's files. Read by `odw library kigen --manifest FILE` and the library
suites."""

import re

PRODUCT_CONTENT = re.compile(r"\bBOM v\d|\bBOM line|\bboard ADR\b|\bthe T1\b|\bOpenDAP T1\b|\bT1 (board|main board|pinout)"
                             r"|^second_source\s*=|\bboard_pinout\b")


def findings(path):
    """`path:line: product content: text` for every line of `path` that carries product content."""
    out = []
    with open(path, encoding="utf-8") as fh:
        for i, line in enumerate(fh, 1):
            if PRODUCT_CONTENT.search(line):
                out.append(f"{path}:{i}: product content: {line.strip()}")
    return out
