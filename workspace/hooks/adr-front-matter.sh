#!/bin/sh
# adr-front-matter (pre-commit, T1-07): odw docs adr on every docs/adr folder that holds a changed ADR, so each ADR's
# front matter passes opendap.adr-front-matter/v1 and its Supersedes / Amends links are answered in the same
# folder. The engine is odw docs' (documentation/odw/adr.py in this checkout); Python 3.11 or later and jsonschema.
here="$(cd "$(dirname "$(readlink -f "$0" 2>/dev/null || echo "$0")")/../.." && pwd)"
[ $# -gt 0 ] || exit 0
dirs=$(for f in "$@"; do dirname "$f"; done | sort -u)
# -P and this checkout's PYTHONPATH alone: a repository's own modules never run in place of the engine.
# shellcheck disable=SC2086 # one argument per folder; folders under docs/adr carry no spaces
PYTHONPATH="$here/core:$here/workspace:$here/documentation" exec python3 -P -m odw.docs adr $dirs
