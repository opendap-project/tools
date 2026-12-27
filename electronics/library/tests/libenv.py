"""The library the generator suites run on: `odw library test --data DIR --out DIR` sets ODAP_LIBRARY_DATA (the
generator data folder) and ODAP_LIBRARY_OUT (the library root); without both, the suites that read a library are
skipped (the golden tests in test_golden.py carry their own fixture). Importing this module configures libconfig and
puts the generators on sys.path."""
from __future__ import annotations

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
LIBRARY = os.path.dirname(HERE)  # electronics/library: the generators
CORE_KICAD = os.path.join(LIBRARY, "..", "..", "core", "kicad")  # core/kicad/kicadcli.py: the kicad-cli locator
for p in (LIBRARY, CORE_KICAD):
    if p not in sys.path:
        sys.path.insert(0, p)

DATA = os.environ.get("ODAP_LIBRARY_DATA")
OUT = os.environ.get("ODAP_LIBRARY_OUT")
if not (DATA and OUT):
    raise unittest.SkipTest("no library to check: run through odw library test --data DIR --out DIR")

import libconfig  # noqa: E402

if libconfig.DATA is None:
    libconfig.configure(DATA, OUT)
