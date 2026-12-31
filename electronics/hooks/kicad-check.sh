#!/bin/sh
# Run KiCad ERC or DRC on the projects that contain the given files.
# Usage: kicad-check.sh erc|drc FILE...
# The former entry point of the kicad-erc and kicad-drc hooks, kept for the tools that call it
# (odw pcb fab, pcb/fab.py): the engine is kicad-check.py, next to it.
here="$(dirname "$0")"
exec python3 "$here/kicad-check.py" "$@"
