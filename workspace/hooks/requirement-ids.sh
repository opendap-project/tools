#!/bin/sh
# requirement-ids (pre-commit, WS-20): when a requirements file or the prefix registry changes, every requirement
# prefix is registered for its owner (odw req prefixes) and no file in the workspace cites an unknown requirement
# (odw req refs; withdrawn or moved citations are warnings). Both read the whole workspace, so the hook runs only
# inside one (odw.workspace.root: a workspace manifest this user owns above the repository); a lone clone skips it and says so.
here="$(cd "$(dirname "$(readlink -f "$0" 2>/dev/null || echo "$0")")/../.." && pwd)"
export PYTHONPATH="$here/core:$here/workspace:$here/documentation"
ws="$(python3 -P -c 'from odw import workspace; print(workspace.root() or "")')" || exit 1
if [ -z "$ws" ]; then
  echo "requirement-ids: no workspace (a manifest.toml this user owns) above $PWD: skipped" >&2
  exit 0
fi
python3 -P -m odw.requirements prefixes --workspace "$ws" || exit 1
# Only the errors: the warnings (withdrawn citations) are reported by odw req refs, not gated here.
out="$(python3 -P -m odw.requirements refs --workspace "$ws" 2>&1)"; rc=$?
printf '%s\n' "$out" | grep -v '^warning: ' >&2
exit $rc
