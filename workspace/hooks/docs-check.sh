#!/bin/sh
# docs-check (pre-commit, WS-20): odw docs check --strict on the Markdown files a commit changes, so every file
# touched meets the docs gates and the rest are fixed as they are touched. The engine is odw docs'
# (documentation/odw/docs.py in this checkout): a repository needs no odw on its PATH; Python 3.11 or later.
here="$(cd "$(dirname "$(readlink -f "$0" 2>/dev/null || echo "$0")")/../.." && pwd)"
[ $# -gt 0 ] || exit 0
# -P and this checkout's PYTHONPATH alone: a repository's own modules never run in place of the engine.
PYTHONPATH="$here/core:$here/workspace:$here/documentation" exec python3 -P -m odw.docs check --strict "$@"
