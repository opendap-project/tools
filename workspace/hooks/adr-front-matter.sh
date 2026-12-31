#!/bin/sh
# adr-front-matter (pre-commit, T1-07): odw docs adr on every docs/adr folder that holds a changed ADR, so each ADR's
# front matter passes opendap.adr-front-matter/v1 and its Supersedes / Amends links are answered in the same
# folder. The engine is odw docs' (documentation/odw/adr.py in this checkout). It validates through odw.schemas,
# which needs jsonschema, so it runs in this checkout's uv project (uv.lock pins it), never on whatever python3
# is on PATH.
here="$(cd "$(dirname "$(readlink -f "$0" 2>/dev/null || echo "$0")")/../.." && pwd)"
[ $# -gt 0 ] || exit 0
if ! command -v uv >/dev/null 2>&1; then
  echo "adr-front-matter: error tool.missing: uv not found" >&2
  echo "  hint: the hook runs in the tools uv project, which pins jsonschema" >&2
  echo "  fix: \"\${ODAP_TOOLS_DIR:-<tools>}/env/setup.sh\"" >&2
  exit 2
fi
dirs=$(for f in "$@"; do dirname "$f"; done | sort -u)
# -P: a repository's own modules never run in place of the engine, which the installed odw package provides.
# shellcheck disable=SC2086 # one argument per folder; folders under docs/adr carry no spaces
exec uv run --quiet --frozen --project "$here" python -P -m odw.docs adr $dirs
