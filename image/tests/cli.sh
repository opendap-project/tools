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
export XDG_DATA_HOME="$tmp/data" XDG_CACHE_HOME="$tmp/cache"
export ODAP_BLACKBIRD_DIR="$tmp/bb"
mkdir -p "$tmp/bb/os/image/mkosi.profiles/disk" "$tmp/bb/os/image/mkosi.profiles/sysroot" "$tmp/bb/emulator/export/bsp" \
  "$tmp/bb/ui/export/fonts"
printf 'OTTO' > "$tmp/bb/ui/export/fonts/Test.otf"
# Each profile names its output in its own mkosi.conf; a BSP is a mkosi config directory.
printf '[Output]\nOutput=blackbird-os-disk\nFormat=disk\n' > "$tmp/bb/os/image/mkosi.profiles/disk/mkosi.conf"
printf '[Output]\nOutput=blackbird-os-sysroot\nFormat=tar\n' > "$tmp/bb/os/image/mkosi.profiles/sysroot/mkosi.conf"
printf 'schema = "opendap.image-profiles/v1"\n[profile.disk]\nbsp = "emulator/export/bsp"\ndev_key = true\nfonts = "ui/export/fonts"\n[profile.sysroot]\n' > "$tmp/bb/os/image/profiles.toml"
printf '[Content]\n' > "$tmp/bb/emulator/export/bsp/mkosi.conf"

run() { out="$("$@" 2>"$tmp/err")"; rc=$?; err="$(cat "$tmp/err")"; }
json_schema() { printf '%s' "$1" | python3 -c 'import json,sys; print(json.load(sys.stdin)["schema"])' 2>/dev/null; }

for t in image security-check; do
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

# The developer commands graduated to the opendap CLI (BP-44): no odw tool for them is left here.
for t in cross deploy dev-key sysroot; do
  [ ! -e "$root/bin/odw-$t" ] || fail "$t: bin/odw-$t is still there (it is opendap $t now)"
done

run "$root/bin/odw-image" path disk --json
[ "$(json_schema "$out")" = opendap.image-output/v1 ] || fail "image path --json: $out"
# disk images built with the virtual board's support package carry the development key's tree, read by the layout opendap dev-key keeps; odw never makes the key.
run "$root/bin/odw-image" build disk --dry-run --json
[ "$rc" = 1 ] && [ "$(json_schema "$out")" = opendap.error/v1 ] || fail "image build disk without a key: exit $rc, $out"
case "$out" in *dev_key.missing*"opendap dev-key create"*) ;; *) fail "image build disk without a key: $out" ;; esac
mkdir -p "$tmp/data/opendap/dev-ssh/tree/root/.ssh" && : > "$tmp/data/opendap/dev-ssh/tree/root/.ssh/authorized_keys"
run "$root/bin/odw-image" build disk --dry-run
[ "$rc" = 0 ] && [ ! -e "$tmp/cache/opendap" ] || fail "image build --dry-run: exit $rc, $err"
case "$err" in *"would build disk"*"--extra-tree=$tmp/data/opendap/dev-ssh/tree"*) ;; *) fail "image build --dry-run: stderr '$err'" ;; esac
# The profile qemu is disk now (blackbird os ADR 0014): refused with the fix, no alias.
run "$root/bin/odw-image" build qemu --dry-run --json
[ "$rc" = 2 ] || fail "image build qemu: exit $rc, $out"
case "$out" in *image.profile_renamed*"odw image build disk"*) ;; *) fail "image build qemu: $out" ;; esac
run "$root/bin/odw-image" build nope --dry-run --json
[ "$rc" = 2 ] && [ "$(json_schema "$out")" = opendap.error/v1 ] || fail "image build nope: exit $rc, $out"

run "$root/bin/odw-security-check" --json
[ "$rc" = 2 ] && [ "$(json_schema "$out")" = opendap.error/v1 ] || fail "security-check without manifests: exit $rc, $out"
# --due reads only the record it is given: no checkout, no network, nothing written.
run "$root/bin/odw-security-check" --due --record "$tmp/no-record" --json
[ "$rc" = 1 ] && [ "$(json_schema "$out")" = opendap.check-result/v1 ] && [ ! -e "$tmp/no-record" ] || fail "security-check --due without a record: exit $rc, $out"
date +%s > "$tmp/record"
run "$root/bin/odw-security-check" --due --record "$tmp/record"
[ "$rc" = 0 ] || fail "security-check --due after a run: exit $rc, $out"

[ "$fails" = 0 ] && echo "tests/cli.sh: every case passes" >&2
[ "$fails" = 0 ]
