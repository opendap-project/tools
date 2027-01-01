#!/usr/bin/env python3
"""odw pcb silk: a board's footprint silk at the craft width, clear of its pads, its neighbours' pads and its
vias, inside its courtyard (CRAFT-05, CRAFT-07), with the pin-1 marks kept (CRAFT-13).

Usage:
    silk.py BOARD.kicad_pcb [--check]

Rewrites the board in place (board.clip, lands.normalise; docs/specs/silk-tool.md). With --check nothing is
written. Exit status: 0 current or written, 1 --check and the silk would change, 2 usage or an unreadable board.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import board  # noqa: E402


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or "-h" in argv or "--help" in argv:
        print(__doc__)
        return 0 if argv else 2
    check = "--check" in argv
    paths = [a for a in argv if a != "--check"]
    if len(paths) != 1 or not paths[0].endswith(".kicad_pcb") or not os.path.isfile(paths[0]):
        sys.stderr.write("silk: give one existing .kicad_pcb file\n")
        return 2
    with open(paths[0], encoding="utf-8") as fh:
        old = fh.read()
    try:
        new = board.clip(old)
    except ValueError as e:
        sys.stderr.write("silk: %s: %s\n" % (paths[0], e))
        return 2
    if new == old:
        print("silk: %s current" % paths[0])
        return 0
    if check:
        print("silk: %s would change (run odw pcb silk %s)" % (paths[0], paths[0]))
        return 1
    with open(paths[0], "w", encoding="utf-8") as fh:
        fh.write(new)
    print("silk: %s written" % paths[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
