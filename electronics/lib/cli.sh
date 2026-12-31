# shellcheck shell=sh
# The shared command-line helpers (core/lib/cli.sh) for this folder's shell tools, sourced (POSIX sh):
# cli_fail CODE MSG HINT FIX [STATUS], cli_usage MSG, cli_json_str, cli_summary NAME FILE (command standard §6).
# The helpers are core/ of this repository when this checkout is one of its folders (the merged tools root), else
# $ODAP_TOOLS_DIR/core (odw sets ODAP_TOOLS_DIR), else core/ of the workspace manifest's tools row (manifest.toml,
# else repos.tsv before HL-28);
# without them, the same error format in its smallest form. cli_root is this checkout.
cli_root="$(cd "$(dirname "$(readlink -f "$0" 2>/dev/null || echo "$0")")/.." && pwd)"
cli_name="${0##*/}"; cli_name="${cli_name#odw-}"
: "${CLI_TOOL:=odw $cli_name}"
CLI_JSON="${CLI_JSON:-0}"

# True when FILE belongs to the user running the tool (POSIX: no test -O).
_cli_mine() { [ -n "$(find "$1" -prune -user "$(id -u)" 2>/dev/null)" ]; }

# core/ beside this folder in the same repository (the merged tools root): the nearest folder at or above
# cli_root with a .git is the repository's top; when that is not cli_root itself, its core/ holds the helpers.
# The .git and the helpers must belong to this user.
_cli_sibling() {
  d="$cli_root"
  while [ ! -e "$d/.git" ]; do
    [ "$d" = / ] && return 1
    d="$(dirname "$d")"
  done
  [ "$d" != "$cli_root" ] && _cli_mine "$d/.git" && [ -f "$d/core/lib/cli.sh" ] && _cli_mine "$d/core/lib/cli.sh" &&
    echo "$d/core"
}

# _cli_row LIST NAME: the workspace path of repository NAME in a manifest.toml (its [[repository]] tables) or a
# repos.tsv; a path that is absolute or climbs out is never printed.
_cli_row() {
  case "$1" in
    */repos.tsv) awk -F'\t' -v want="$2" 'NR > 1 { n = split($2, a, "/"); if (a[n] == want && $1 !~ /(^\/|\.\.)/) print $1 }' "$1" ;;
    *) awk -v want="$2" '
    /^\[\[repository\]\]/ { t = 1; p = ""; r = ""; next }
    /^\[/ { t = 0 }
    t && /^path *=/ { split($0, a, "\""); p = a[2] }
    t && /^repository *=/ { split($0, a, "\""); r = a[2] }
    t && p != "" && r != "" { n = split(r, b, "/"); if (b[n] == want && p !~ /(^\/|\.\.)/) { print p; exit } p = ""; r = "" }
  ' "$1" ;;
  esac
}

# _cli_list DIR: DIR's workspace list (a manifest.toml with the workspace schema, else a repos.tsv), if any.
_cli_list() {
  if [ -f "$1/manifest.toml" ] && grep -q '^schema *= *"opendap.workspace-manifest/v1"' "$1/manifest.toml"; then
    echo "$1/manifest.toml"
  elif [ -f "$1/repos.tsv" ]; then
    echo "$1/repos.tsv"
  fi
}

_cli_host() {
  _cli_sibling && return 0
  # The tools root (ODAP_TOOLS_DIR, which odw exports): its core/ holds the helpers (HL-71).
  [ -n "${ODAP_TOOLS_DIR:-}" ] && [ -f "$ODAP_TOOLS_DIR/core/lib/cli.sh" ] && { echo "$ODAP_TOOLS_DIR/core"; return 0; }
  d="$cli_root"
  while [ "$d" != / ]; do
    # Only a workspace this user owns: a manifest someone else wrote never names code to source.
    l="$(_cli_list "$d")"
    if [ -n "$l" ] && _cli_mine "$l"; then
      p="$(_cli_row "$l" tools)"
      [ -n "$p" ] && echo "$d/$p/core"
      return 0
    fi
    d="$(dirname "$d")"
  done
}
_cli_h="$(_cli_host || true)"
if [ -n "$_cli_h" ] && [ -f "$_cli_h/lib/cli.sh" ] && _cli_mine "$_cli_h/lib/cli.sh"; then
  # shellcheck source=/dev/null
  . "$_cli_h/lib/cli.sh"
else
  cli_fail() { printf '%s: error %s: %s\n  hint: %s\n  fix: %s\n' "$CLI_TOOL" "$1" "$2" "$3" "$4" >&2; exit "${5:-1}"; }
  cli_usage() { cli_fail "input.invalid" "$1" "the usage is in $CLI_TOOL --help" "$CLI_TOOL --help" 2; }
  cli_summary() { awk -F'"' -v n="$1" '/^name *=/ { name = $2 } /^summary *=/ && name == n { print $2; exit }' "$2" 2>/dev/null || true; }
fi

# cli_header FILE LAST: --help: `<tool>: <summary>` (this root's tools.toml), then lines 3 to LAST of the header.
cli_header() {
  printf '%s: %s\n' "$CLI_TOOL" "$(cli_summary "${CLI_TOOL#* }" "$cli_root/tools.toml")"
  sed -n "3,${2}p" "$1" | sed 's/^# \{0,1\}//'
}
