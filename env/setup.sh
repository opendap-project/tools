#!/bin/sh
# Set up an OpenDAP developer host (macOS). Safe to run again.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"

usage() {
  cat <<'USAGE'
setup.sh: set up an OpenDAP developer host (macOS); safe to run again

usage: public/tools/env/setup.sh [--check [--json]]

  (none)    install and update everything: Homebrew packages, Git LFS, the Rust targets and cargo tools,
            KiCad's Interactive HTML BOM, Freerouting, odw and opendap (with its plugins) on ~/.local/bin, the global
            Git ignore
  --check   install nothing: say what is missing, one line each, and exit 1 if anything is
  --json    with --check: one opendap.check-result/v1 document on stdout
  -h, --help  show this help
USAGE
}

targets="aarch64-unknown-linux-gnu aarch64-unknown-linux-musl thumbv6m-none-eabi thumbv8m.main-none-eabihf riscv32imac-unknown-none-elf"
cargo_tools="cargo-nextest cargo-deny cargo-zigbuild"
ignore_patterns="*.noindex target .venv .pytest_cache .ruff_cache .mypy_cache mkosi.output mkosi.cache mkosi.builddir"
opendap_plugins="opendap-cross opendap-deploy opendap-dev-key opendap-sysroot"

# True when FILE is not a link and belongs to the user running setup (POSIX: no test -O).
mine() { [ ! -L "$1" ] && [ -n "$(find "$1" -prune -user "$(id -u)" 2>/dev/null)" ]; }

# The workspace's host checkout: ODAP_HOST_DIR, else the host row of the workspace manifest (manifest.toml, else
# repos.tsv before HL-28), read only from a list this user owns (as every workspace lookup: a manifest someone else
# wrote never names code to build).
host_dir() {
  [ -n "${ODAP_HOST_DIR:-}" ] && { echo "$ODAP_HOST_DIR"; return; }
  ws="$(cd "$here/../../.." && pwd)"
  if [ -f "$ws/manifest.toml" ] && grep -q '^schema *= *"opendap.workspace-manifest/v1"' "$ws/manifest.toml"; then
    mine "$ws/manifest.toml" || return 1
    row="$(awk '
      /^\[\[repository\]\]/ { t = 1; p = ""; r = ""; next }
      /^\[/ { t = 0 }
      t && /^path *=/ { split($0, a, "\""); p = a[2] }
      t && /^repository *=/ { split($0, a, "\""); r = a[2] }
      t && p != "" && r != "" { if (r ~ /\/host$/ && p !~ /(^\/|\.\.)/) { print p; exit } p = ""; r = "" }
    ' "$ws/manifest.toml")"
  else
    mine "$ws/repos.tsv" || return 1
    row="$(awk -F'\t' 'NR > 1 && $2 ~ /\/host$/ && $1 !~ /(^\/|\.\.)/ { print $1; exit }' "$ws/repos.tsv")"
  fi
  [ -n "$row" ] && echo "$ws/$row"
}

global_ignore() {
  ignore="${XDG_CONFIG_HOME:-$HOME/.config}/git/ignore"
  [ -n "$(git config --global core.excludesFile || true)" ] && ignore="$(git config --global core.excludesFile)"
  echo "$ignore"
}

json_str() { printf '"%s"' "$(printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g')"; }

# What a finished setup has, checked without changing anything; $1 = json for the document.
check() {
  missing=0 mode="${1:-text}" results="" n=0
  report() {
    n=$((n + 1))
    if [ "$1" = ok ]; then verdict=pass; else verdict=fail; missing=1; fi
    if [ "$mode" = json ]; then
      results="$results${results:+,}{\"id\": \"setup.$n\", \"verdict\": \"$verdict\", \"message\": $(json_str "$2")}"
    elif [ "$1" = ok ]; then echo "ok       $2"; else echo "missing  $2"; fi
  }
  if brew bundle check --file="$here/Brewfile" >/dev/null 2>&1; then report ok "Homebrew packages (Brewfile)"; else report no "Homebrew packages (Brewfile): run setup.sh"; fi
  if [ -n "$(git config --global filter.lfs.process || true)" ]; then report ok "Git LFS"; else report no "Git LFS: git lfs install --skip-repo"; fi
  installed="$(rustup target list --installed 2>/dev/null || true)"
  for t in $targets; do
    if printf '%s\n' "$installed" | grep -qxF "$t"; then report ok "Rust target $t"; else report no "Rust target $t: rustup target add $t"; fi
  done
  for c in $cargo_tools; do
    if command -v "$c" >/dev/null 2>&1; then report ok "$c"; else report no "$c: cargo binstall -y --locked $c"; fi
  done
  if "$here/../electronics/bin/odw-route" install --check >/dev/null 2>&1; then report ok "Freerouting (odw route)"; else report no "Freerouting (odw route): odw route install"; fi
  if [ -x "$HOME/.local/bin/odw" ]; then report ok "odw on ~/.local/bin"; else report no "odw on ~/.local/bin: run setup.sh"; fi
  for b in opendap $opendap_plugins; do
    if [ -x "$HOME/.local/bin/$b" ]; then report ok "$b on ~/.local/bin"; else report no "$b on ~/.local/bin: run setup.sh"; fi
  done
  ignore="$(global_ignore)"
  for pattern in $ignore_patterns; do
    if [ -f "$ignore" ] && grep -qxF "$pattern" "$ignore"; then report ok "global Git ignore: $pattern"; else report no "global Git ignore: $pattern ($ignore)"; fi
  done
  if [ "$mode" = json ]; then
    printf '{"schema": "opendap.check-result/v1", "tool": {"name": "setup.sh"}, "subject": {"repo": "public/tools", "path": "env/setup.sh"}, "generated": "%s", "results": [%s]}\n' \
      "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$results"
  fi
  return "$missing"
}

case "${1:-}" in
  -h|--help) usage; exit 0 ;;
  --check)
    case "${2:-}" in
      "") check text; exit $? ;;
      --json) [ $# -eq 2 ] || { echo "setup.sh: --check takes only --json" >&2; exit 2; }; check json; exit $? ;;
      *) echo "setup.sh: --check takes only --json" >&2; exit 2 ;;
    esac ;;
  --json) echo "setup.sh: --json goes with --check (setup.sh --check --json)" >&2; exit 2 ;;
  "") ;;
  *) echo "setup.sh: unknown argument $1 (setup.sh --help)" >&2; exit 2 ;;
esac

echo "== Homebrew packages"
brew bundle --file="$here/Brewfile"

echo "== Git LFS"
git lfs install --skip-repo

echo "== Rust targets"
# aarch64 Linux (Blackbird OS, glibc and musl), Cortex-M0+ (STM32U0), Cortex-M33 and RISC-V (RP2350)
# shellcheck disable=SC2086 # one word per target
rustup target add $targets

echo "== Rust cargo tools"
# shellcheck disable=SC2086 # one word per tool
cargo binstall -y --locked $cargo_tools

echo "== KiCad"
kicad_cli="${KICAD_CLI:-/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli}"
if [ -x "$kicad_cli" ]; then
  "$kicad_cli" version
  kicad_py="/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3"
  # Interactive HTML BOM runs inside KiCad's own Python, which provides pcbnew.
  "$kicad_py" -m pip install --quiet --upgrade "InteractiveHtmlBom==2.12.0"
  # KiKit draws odw pcb panel's production panels (electronics/pcb/panel/build.py), in the same Python: the pinned
  # release and its dependencies, each checked against its hash.
  "$kicad_py" -m pip install --quiet --require-hashes -r "$here/../electronics/pcb/panel/kikit-requirements.txt"
else
  echo "KiCad 10 not found: install it from https://www.kicad.org/download/macos/" >&2
fi

echo "== Freerouting"
# The autorouter odw route runs: the release pinned by sha256 in electronics/pcb/route/freerouting.toml (a native
# build, no JDK), fetched through the verified fetch cache into ~/.cache/opendap/freerouting/.
"$here/../electronics/bin/odw-route" install

echo "== Design applications"
for app in FreeCAD Blender; do
  plist="/Applications/$app.app/Contents/Info.plist"
  if [ -f "$plist" ]; then
    v="$(/usr/libexec/PlistBuddy -c "Print :CFBundleShortVersionString" "$plist" 2>/dev/null || true)"
    [ -n "$v" ] || v="$(/usr/libexec/PlistBuddy -c "Print :CFBundleVersion" "$plist" 2>/dev/null || echo unknown)"
    echo "$app $v"
  else
    echo "$app not found: install it from its official site" >&2
  fi
done

echo "== odw"
# The maintainers' umbrella command (command standard §1): odw, built from the workspace domain's
# dispatch/, through the Cargo workspace in that folder (so its rust-toolchain.toml applies), into its
# target/, linked onto PATH; it finds every tool through the workspace roots' tools.toml, then PATH. Its earlier
# name, odapkit, was removed in tools v0.5.20: a link to the removed alias is dropped.
odw_dir="$(cd "$here/../workspace" && pwd)"
(cd "$odw_dir" && CARGO_BUILD_JOBS="${CARGO_BUILD_JOBS:-4}" cargo build --release --locked)
mkdir -p "$HOME/.local/bin"
ln -sf "$odw_dir/target/release/odw" "$HOME/.local/bin/odw"
old="$HOME/.local/bin/odapkit"
if [ -L "$old" ] && case "$(readlink "$old")" in */host/bin/odapkit) true ;; *) false ;; esac; then rm "$old"; fi
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo "Add ~/.local/bin to PATH to run odw" >&2 ;; esac
echo "linked ~/.local/bin/odw; odw help lists the tools"

echo "== opendap"
# The developer CLI and its plugins (opendap cross, deploy, dev-key, sysroot): maintainers use them too (a
# maintainer tool may use opendap, never the reverse; host CLI spec §5). Installed from the workspace's host
# checkout into ~/.local/bin, beside odw, where opendap finds its plugins.
host="$(host_dir || true)"
if [ -n "$host" ] && [ -f "$host/cli/Cargo.toml" ] && mine "$host" && mine "$host/cli/Cargo.toml"; then
  (cd "$host" && CARGO_BUILD_JOBS="${CARGO_BUILD_JOBS:-4}" cargo install --locked --path cli --root "$HOME/.local")
  echo "installed opendap and $opendap_plugins in ~/.local/bin"
else
  echo "no host checkout of yours (ODAP_HOST_DIR, or the host row of a workspace manifest you own): clone it with scripts/bootstrap.sh and run setup.sh again" >&2
fi

echo "== Generated trees out of the Spotlight index"
# odw noindex renames target/, .venv/, test caches and mkosi trees to <name>.noindex behind a symlink; the global
# Git ignore must cover both, because repositories ignore target/ as a directory only.
ignore="$(global_ignore)"
mkdir -p "$(dirname "$ignore")"; touch "$ignore"
set -f  # the patterns are words, not globs
for pattern in $ignore_patterns; do
  grep -qxF "$pattern" "$ignore" || echo "$pattern" >> "$ignore"
done
set +f
echo "global Git ignore: $ignore; run odw noindex --apply <workspace> after builds create new trees"

echo "== QEMU for virtual devices"
# A source build with the patches OpenDAP carries (about ten minutes); not run automatically.
"$here/bin/odw-qemu" status || echo "run: odw qemu install"

echo "== Virtual T1 network"
# The LAN for the virtual T1 needs administrator rights once; it is not run automatically.
"$here/bin/odw-vmnet" status || true

echo "== Done"
