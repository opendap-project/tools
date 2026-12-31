#!/bin/sh
# The command-line contract of every toolkit-image tool (command standard §6), run without a device,
# a VM or the network: --help, an unknown flag, --json documents and --dry-run, on temporary folders.
# Usage: tests/cli.sh   (exit 0 when every case passes; each failure is printed)
set -u
# Tests never inherit a hook's GIT_* variables (HL-64): under pre-commit, git exports GIT_DIR, GIT_INDEX_FILE and
# others, and a tool's git would act on the repository being committed.
for v in $(env | sed -n 's/^\(GIT_[A-Za-z0-9_]*\)=.*/\1/p'); do unset "$v"; done
root="$(cd "$(dirname "$0")/.." && pwd)"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
fails=0
fail() { echo "FAIL: $*" >&2; fails=$((fails + 1)); }

# Isolated host folders: no key, no sysroot, no cache of the person running the tests.
export XDG_DATA_HOME="$tmp/data" XDG_CACHE_HOME="$tmp/cache" ODAP_SYSROOT_DIR="$tmp/sysroot"
export ODAP_BLACKBIRD_DIR="$tmp/bb"
mkdir -p "$tmp/bb/os/image/mkosi.profiles/qemu" "$tmp/bb/os/image/mkosi.profiles/sysroot" "$tmp/bb/emulator/export/bsp" \
  "$tmp/bb/ui/export/fonts"
printf 'OTTO' > "$tmp/bb/ui/export/fonts/Test.otf"
# Each profile names its output in its own mkosi.conf; a BSP is a mkosi config directory.
printf '[Output]\nOutput=blackbird-os-qemu\nFormat=disk\n' > "$tmp/bb/os/image/mkosi.profiles/qemu/mkosi.conf"
printf '[Output]\nOutput=blackbird-os-sysroot\nFormat=tar\n' > "$tmp/bb/os/image/mkosi.profiles/sysroot/mkosi.conf"
printf '[Content]\n' > "$tmp/bb/emulator/export/bsp/mkosi.conf"

run() { out="$("$@" 2>"$tmp/err")"; rc=$?; err="$(cat "$tmp/err")"; }
json_schema() { printf '%s' "$1" | python3 -c 'import json,sys; print(json.load(sys.stdin)["schema"])' 2>/dev/null; }
json_field() { printf '%s' "$1" | python3 -c 'import json,sys; v=json.load(sys.stdin)[sys.argv[1]]; print(json.dumps(v) if isinstance(v, list) else v)' "$2" 2>/dev/null; }

for t in cross deploy dev-key image security-check sysroot; do
  exe="$root/bin/odw-$t"
  summary="$(awk -F'"' -v n="$t" '/^name *=/ { name = $2 } /^summary *=/ && name == n { print $2; exit }' "$root/tools.toml")"
  [ -n "$summary" ] || fail "$t: not declared in tools.toml"
  run "$exe" --help
  [ "$rc" = 0 ] || fail "$t --help: exit $rc"
  [ "$(printf '%s\n' "$out" | head -1)" = "odw $t: $summary" ] || fail "$t --help: first line '$(printf '%s\n' "$out" | head -1)'"
  # The odapkit-<tool> links were removed in tools v0.5.20 (HL-119).
  [ ! -e "$root/bin/odapkit-$t" ] || fail "$t: bin/odapkit-$t is still there"
  run "$exe" --odw-no-such-flag
  [ "$rc" = 2 ] || fail "$t unknown flag: exit $rc"
  case "$err" in *"error input.invalid:"*"hint: "*"fix: "*) ;; *) fail "$t unknown flag: stderr '$err'" ;; esac
done

# The helper lookup of lib/odapkit.sh and security-check (core/ of the tools root).
(cd "$root" && python3 -m unittest -q tests.test_host_lookup 2>"$tmp/err") || fail "host lookup: $(cat "$tmp/err")"
# Other repositories' checkouts, merged into the blackbird root or not (HL-84).
(cd "$root" && python3 -m unittest -q tests.test_repo_lookup 2>"$tmp/err") || fail "repo lookup: $(cat "$tmp/err")"

run "$root/bin/odw-dev-key" create --dry-run
[ "$rc" = 0 ] && [ ! -e "$tmp/data/opendap" ] || fail "dev-key create --dry-run: exit $rc or wrote $tmp/data"
run "$root/bin/odw-dev-key" path --json
[ "$(json_schema "$out")" = opendap.dev-key/v1 ] || fail "dev-key path --json: $out"

run "$root/bin/odw-sysroot" path --json
[ "$(json_schema "$out")" = opendap.sysroot/v1 ] || fail "sysroot path --json: $out"
run "$root/bin/odw-sysroot" install --no-build --dry-run
[ "$rc" = 1 ] && [ ! -e "$tmp/sysroot" ] || fail "sysroot install --dry-run without a build: exit $rc"
case "$err" in *"would fail"*) ;; *) fail "sysroot install --dry-run: stderr '$err'" ;; esac

run "$root/bin/odw-image" path qemu --json
[ "$(json_schema "$out")" = opendap.image-output/v1 ] || fail "image path --json: $out"
run "$root/bin/odw-image" build qemu --dry-run
[ "$rc" = 0 ] && [ ! -e "$tmp/data/opendap" ] && [ ! -e "$tmp/cache/opendap" ] || fail "image build --dry-run: exit $rc, $err"
case "$err" in *"would build qemu"*) ;; *) fail "image build --dry-run: stderr '$err'" ;; esac
run "$root/bin/odw-image" build nope --dry-run --json
[ "$rc" = 2 ] && [ "$(json_schema "$out")" = opendap.error/v1 ] || fail "image build nope: exit $rc, $out"

mkdir -p "$tmp/ws"
printf '[workspace]\n\n[workspace.metadata.odap]\ndeploy = ["odap-a", "odap-b"]\nrestart = ["odap-a.service"]\n' > "$tmp/ws/Cargo.toml"
out="$(cd "$tmp/ws" && "$root/bin/odw-deploy" --dry-run --json 2>"$tmp/err")"; rc=$?
[ "$rc" = 0 ] && [ "$(json_schema "$out")" = opendap.deploy/v1 ] || fail "deploy --dry-run --json: exit $rc, $out $(cat "$tmp/err")"
[ ! -e "$tmp/ws/target" ] || fail "deploy --dry-run built"

# Per-package deploy metadata (one Cargo workspace for several extensions): each crate names its extension and units.
mkdir -p "$tmp/pk/a/src" "$tmp/pk/b/src" "$tmp/pk/c/src"
printf '[workspace]\nmembers = ["a", "b", "c"]\nresolver = "3"\n' > "$tmp/pk/Cargo.toml"
for c in a b c; do echo 'fn main() {}' > "$tmp/pk/$c/src/main.rs"; done
printf '[package]\nname = "p-a"\nversion = "0.1.0"\nedition = "2024"\n[package.metadata.opendap.deploy]\nextension = "system"\nrestart = ["p-a.service"]\n' > "$tmp/pk/a/Cargo.toml"
printf '[package]\nname = "p-b"\nversion = "0.1.0"\nedition = "2024"\n[package.metadata.opendap.deploy]\nextension = "board"\nrestart = ["p-b.service"]\n' > "$tmp/pk/b/Cargo.toml"
printf '[package]\nname = "p-c"\nversion = "0.1.0"\nedition = "2024"\n' > "$tmp/pk/c/Cargo.toml"
out="$(cd "$tmp/pk" && "$root/bin/odw-deploy" --dry-run --json 2>"$tmp/err")"; rc=$?
[ "$rc" = 0 ] && [ "$(json_field "$out" extension)" = odap-dev-system ] && [ "$(json_field "$out" crates)" = '["p-a"]' ] \
  && [ "$(json_field "$out" restart)" = '["p-a.service"]' ] || fail "deploy per package (default extension): exit $rc, $out $(cat "$tmp/err")"
out="$(cd "$tmp/pk" && "$root/bin/odw-deploy" --dry-run --json --extension board 2>"$tmp/err")"; rc=$?
[ "$rc" = 0 ] && [ "$(json_field "$out" extension)" = odap-dev-board ] && [ "$(json_field "$out" crates)" = '["p-b"]' ] \
  || fail "deploy --extension board: exit $rc, $out $(cat "$tmp/err")"
out="$(cd "$tmp/pk" && "$root/bin/odw-deploy" --dry-run --json p-b 2>"$tmp/err")"; rc=$?
[ "$rc" = 0 ] && [ "$(json_field "$out" extension)" = odap-dev-board ] || fail "deploy p-b: the crate's extension: exit $rc, $out"
out="$(cd "$tmp/pk" && "$root/bin/odw-deploy" --dry-run --json p-a p-b 2>"$tmp/err")"; rc=$?
[ "$rc" = 2 ] && [ "$(json_schema "$out")" = opendap.error/v1 ] || fail "deploy across two extensions: exit $rc, $out"
[ ! -e "$tmp/pk/target" ] || fail "deploy --dry-run built"
printf '[package]\nname = "p-c"\nversion = "0.1.0"\nedition = "2024"\n[package.metadata.opendap.deploy]\nextension = "x;touch pwned"\nrestart = ["a.service; reboot"]\n' > "$tmp/pk/c/Cargo.toml"
out="$(cd "$tmp/pk" && "$root/bin/odw-deploy" --dry-run --json p-c 2>"$tmp/err")"; rc=$?
[ "$rc" = 2 ] && [ "$(json_schema "$out")" = opendap.error/v1 ] || fail "deploy with an unsafe extension name: exit $rc, $out"
printf '[package]\nname = "p-c"\nversion = "0.1.0"\nedition = "2024"\n[package.metadata.opendap.deploy]\nextension = "system"\nrestart = ["a.service; reboot"]\n' > "$tmp/pk/c/Cargo.toml"
out="$(cd "$tmp/pk" && "$root/bin/odw-deploy" --dry-run --json 2>"$tmp/err")"; rc=$?
[ "$rc" = 2 ] && [ "$(json_schema "$out")" = opendap.error/v1 ] || fail "deploy with an unsafe unit: exit $rc, $out"
mkdir -p "$tmp/bad;x"
printf '[workspace]\n\n[workspace.metadata.odap]\ndeploy = ["a"]\nrestart = []\n' > "$tmp/bad;x/Cargo.toml"
out="$(cd "$tmp/bad;x" && "$root/bin/odw-deploy" --dry-run --json 2>"$tmp/err")"; rc=$?
[ "$rc" = 2 ] || fail "deploy from a folder with an unsafe name: exit $rc, $out"

out="$(cd "$tmp/ws" && "$root/bin/odw-cross" --dry-run --json build -p odap-a 2>"$tmp/err")"; rc=$?
[ "$(json_schema "$out")" = opendap.cross-command/v1 ] || fail "cross --dry-run --json: exit $rc, $out $(cat "$tmp/err")"

run "$root/bin/odw-security-check" --json
[ "$rc" = 2 ] && [ "$(json_schema "$out")" = opendap.error/v1 ] || fail "security-check without manifests: exit $rc, $out"

[ "$fails" = 0 ] && echo "tests/cli.sh: every case passes" >&2
[ "$fails" = 0 ]
