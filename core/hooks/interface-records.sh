#!/bin/sh
# interface-records (shared pre-commit hook, HL-47): every interface folder holding a changed file passes
# odw interface check: its record is opendap.interface/v1, its profiles refine the record's bases and its data is
# valid against them (core/docs/specs/interface-records.md). The check validates through odw.schemas, which needs
# jsonschema, so it runs in this checkout's uv project (uv.lock pins it), never on whatever python3 is on PATH.
# Run from the consumer's root, with the paths pre-commit passes (files under an interfaces/<id>/ folder).
here="$(cd "$(dirname "$(readlink -f "$0" 2>/dev/null || echo "$0")")/../.." && pwd)"
if ! command -v uv >/dev/null 2>&1; then
  echo "interface-records: error tool.missing: uv not found" >&2
  echo "  hint: the hook runs in the tools uv project, which pins jsonschema" >&2
  echo "  fix: \"\${ODAP_TOOLS_DIR:-<tools>}/env/setup.sh\"" >&2
  exit 2
fi
folders=""
for f in "$@"; do
  d="$(printf '%s\n' "$f" | sed -n 's#^\(\(.*/\)\{0,1\}interfaces/[^/]*\)/.*#\1#p')"
  [ -n "$d" ] && [ -f "$d/interface.toml" ] || continue
  case " $folders " in *" $d "*) ;; *) folders="$folders $d" ;; esac
done
[ -z "$folders" ] && exit 0
# shellcheck disable=SC2086 # folders are interface folder paths, one word each
exec uv run --quiet --frozen --project "$here" python -P -m odw.interfaces check $folders
