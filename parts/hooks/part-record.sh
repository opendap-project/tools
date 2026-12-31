#!/bin/sh
# part-record (shared pre-commit hook, HL-14): libs parts/manifest.toml is a valid opendap.part/v1 record, its ids
# unique and their manufacturer parts the library keys. The check validates through odw.schemas, which needs
# jsonschema, so it runs in this checkout's uv project (uv.lock pins it), never on whatever python3 is on PATH.
# Run from the consumer's root, with the manifest paths pre-commit passes.
here="$(cd "$(dirname "$(readlink -f "$0" 2>/dev/null || echo "$0")")/../.." && pwd)"
if ! command -v uv >/dev/null 2>&1; then
  echo "part-record: error tool.missing: uv not found" >&2
  echo "  hint: the hook runs in the tools uv project, which pins jsonschema" >&2
  echo "  fix: \"\${ODAP_TOOLS_DIR:-<tools>}/env/setup.sh\"" >&2
  exit 2
fi
PYTHONPATH="$here/parts/sourcing" exec uv run --quiet --frozen --project "$here" \
  python -P "$here/parts/sourcing/__main__.py" manifest check "$@"
