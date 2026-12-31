#!/usr/bin/env python3
"""Make a STEP file written by FreeCAD (OpenCASCADE's STEP writer) byte-stable.

The writer stamps FILE_NAME with the export path and time, and names every product
"Open CASCADE STEP translator <version> <n>", n counting the exports of the FreeCAD session, so a
model's bytes depended on the time and on how many models the same run had exported before it.
normalise() writes both from the model's own name and a fixed stamp. Plain Python, so the model
scripts (run by freecadcmd) and the tests share it.
"""

import re

STAMP = "2026-01-01T00:00:00"

_FILE_NAME = re.compile(r"FILE_NAME\('[^']*','[^']*'")
_PRODUCT = re.compile(r"PRODUCT\('Open CASCADE STEP translator[^']*',\s*'Open CASCADE STEP translator[^']*'")


def normalise(text: str, name: str, stamp: str = STAMP) -> str:
    """The STEP text with FILE_NAME as <name>.step at the stamp and each translator product named <name>."""
    text = _FILE_NAME.sub(lambda _: "FILE_NAME('%s.step','%s'" % (name, stamp), text, count=1)
    return _PRODUCT.sub(lambda _: "PRODUCT('%s','%s'" % (name, name), text)


def normalise_file(path: str, name: str) -> None:
    with open(path) as fh:
        text = fh.read()
    with open(path, "w") as fh:
        fh.write(normalise(text, name))
