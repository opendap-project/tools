#!/bin/sh
# Build a fab + assembly package for one KiCad project, locally.
# Usage: fab-package.sh PROJECT.kicad_pro [--out DIR] [--skip-checks] [--json] [--variant NAME]
#                        [--stackup STACKUP.toml] [--notes FAB-NOTES.toml] [--title TEXT]
#        fab-package.sh PROJECT.kicad_pro --check
# Output (default): <project dir>/fab/<name>-<git describe>/  (fab/ is never committed)
# --check runs only the checks the package needs (the project's files, ERC and DRC) and writes
# nothing. --json prints opendap.fab-package/v1 (name, revision, out, files) on stdout and the
# progress on stderr. ERC and DRC run through ../hooks/kicad-check.sh, the kicad-erc and kicad-drc hooks' engine.
# Flex mode (RFC 0023 §4): when <project>.craft.toml says process = "flex" or "rigid-flex", the checks add
# pcb/flexfab.py's fab gate (role layers named, bend areas named, fab notes, the fab's coverlay expansion) and
# the package adds a Gerber per flex role layer in use (stiffeners, bend lines, shield film), the flex drawing
# (outline, dimensions, stiffeners and bend lines) and the flex fabrication table (layers, stiffeners, bends).
# Board steps (pcb/fab/): the paste layers are replotted from a copy of the board without the paste of the
# parts not fitted in --variant (the base population without it), with KiCad's Python (board.py), which also
# writes the board facts; <name>-fab-notes.md comes from those facts, --notes, --stackup and, for a flex, the
# flex document (notes.py); --stackup also draws <name>-stackup.svg and .pdf (stackdraw.py, titled --title).
# --variant also selects the variant of the Gerbers' fab layers, the pick-and-place and the BOM.
# Example: fab-package.sh hardware/board.kicad_pro --check
# Exit status: 0 package written (or checks pass), 1 a check or an export failed, 2 usage error.
set -eu
usage() {
  printf 'fab-package.sh: error input.invalid: %s\n  hint: the usage is in fab-package.sh --help\n  fix: fab-package.sh --help\n' "$1" >&2
  exit 2
}
pro=""; out=""; skip=0; check=0; json=0; variant=""; stackup=""; notes=""; title=""
while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help) sed -n '2,20s/^# \{0,1\}//p' "$0"; exit 0;;
    --out) [ $# -ge 2 ] || usage "--out needs a DIR"; out="$2"; shift 2;;
    --skip-checks) skip=1; shift;;
    --check) check=1; shift;;
    --json) json=1; shift;;
    --variant) [ $# -ge 2 ] || usage "--variant needs a NAME"; variant="$2"; shift 2;;
    --stackup) [ $# -ge 2 ] || usage "--stackup needs a FILE"; stackup="$2"; shift 2;;
    --notes) [ $# -ge 2 ] || usage "--notes needs a FILE"; notes="$2"; shift 2;;
    --title) [ $# -ge 2 ] || usage "--title needs a TEXT"; title="$2"; shift 2;;
    -*) usage "unknown flag $1";;
    *) pro="$1"; shift;;
  esac
done
[ -f "$pro" ] || usage "no project file ${pro:-given} (PROJECT.kicad_pro)"
for f in "$stackup" "$notes"; do [ -z "$f" ] || [ -f "$f" ] || usage "no file $f"; done
case "$stackup" in ""|/*) ;; *) stackup="$(pwd)/$stackup";; esac
case "$notes" in ""|/*) ;; *) notes="$(pwd)/$notes";; esac
here="$(cd "$(dirname "$0")/.." && pwd)"  # electronics/ (this script is pcb/fab-package.sh)
# The kicad-erc and kicad-drc hooks' engine, in this folder's hooks/ (HL-71 phase 3).
kicad_check="$here/hooks/kicad-check.sh"
[ -x "$kicad_check" ] || {
  printf 'fab-package.sh: error repo.not_found: kicad-check.sh not found at %s\n  hint: ERC and DRC run through the electronics folder'"'"'s hooks/kicad-check.sh\n  fix: git -C "%s" status\n' "$kicad_check" "$here" >&2
  exit 2
}
# With --json, stdout carries only the document: the progress goes to stderr.
if [ "$json" = 1 ]; then exec 3>&1 1>&2; fi
dir="$(cd "$(dirname "$pro")" && pwd)"; name="$(basename "$pro" .kicad_pro)"
pcb="$dir/$name.kicad_pcb"; sch="$dir/$name.kicad_sch"
# kicad-cli as core/kicad/kicadcli.py finds it: $KICAD_CLI, else KiCad.app's ($KICAD_APP), else PATH.
kicad_app="${KICAD_APP:-/Applications/KiCad/KiCad.app}"
kicad_cli="${KICAD_CLI:-$kicad_app/Contents/MacOS/kicad-cli}"
kicad_py="${KICAD_PYTHON:-$kicad_app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3}"
[ -x "$kicad_cli" ] || kicad_cli="$(command -v kicad-cli)"
rev="$(git -C "$dir" describe --tags --always --dirty 2>/dev/null || echo untracked)"
py3="${ODAPKIT_PYTHON3:-python3}"
# A component that pins libs (component.toml [consumes] libs) reads it through ODAP_LIBS_DIR: the workspace's libs
# checkout, which must be at the pinned tag (consumes.py prints the error and its fix otherwise).
libs="$("$py3" -P "$here/pcb/consumes.py" libs-dir "$pcb")" || exit 1
if [ -n "$libs" ]; then export ODAP_LIBS_DIR="$libs"; fi
flexfab="$here/pcb/flexfab.py"
# The process comes from the craft configuration through the TOML parser; a parse error or an unknown
# process stops the package (fail closed).
if ! process="$("$py3" -P "$flexfab" "$pcb" --process)"; then
  echo "fab-package.sh: cannot read the process from $name.craft.toml" >&2
  exit 1
fi
flex=0
case "$process" in flex|rigid-flex) flex=1 ;; esac
flex_check() {
  # Every board goes through the gate: a rigid board that draws on a flex role layer fails it too.
  [ "$flex" = 1 ] && echo "== Flex fab gate (RFC 0023)"
  "$py3" -P "$flexfab" "$pcb" --table >/dev/null 2>&1 && return 0
  "$py3" -P "$flexfab" "$pcb" --errors | sed 's/^/  /' >&2
  echo "fab-package.sh: the flex fab gate failed; see the items above (odw craft check runs the full flex checks)" >&2
  exit 1
}

if [ "$check" -eq 1 ]; then
  [ -f "$pcb" ] && [ -f "$sch" ] || { echo "fab-package.sh: $name needs $name.kicad_pcb and $name.kicad_sch" >&2; exit 1; }
  echo "== ERC / DRC"
  "$kicad_check" erc "$sch"
  "$kicad_check" drc "$pcb"
  flex_check
  echo "== Checks pass: $name ($rev); nothing written"
  exit 0
fi
if [ $skip -eq 0 ]; then
  echo "== ERC / DRC"
  "$kicad_check" erc "$sch"
  "$kicad_check" drc "$pcb"
  flex_check
else
  rev="$rev-UNCHECKED"
  echo "WARNING: ERC/DRC skipped; the package is marked UNCHECKED." >&2
fi

out="${out:-$dir/fab/$name-$rev}"
rm -rf "$out"; mkdir -p "$out/gerbers"
log="$out/kicad-cli.log"
echo "== Gerbers and drill"
"$kicad_cli" pcb export gerbers ${variant:+--variant "$variant"} --output "$out/gerbers/" "$pcb" >>"$log" 2>&1
"$kicad_cli" pcb export drill --output "$out/gerbers/" --format excellon --excellon-units mm --generate-map --map-format pdf "$pcb" >>"$log" 2>&1
if [ "$flex" = 1 ]; then
  echo "== Flex layers, drawing and table"
  roles="$("$py3" -P "$flexfab" "$pcb" --layers | paste -sd, -)"
  if [ -n "$roles" ]; then
    # One Gerber per role layer, named after the layer (<name>-B_Stiffener_PI.gbr); a separate folder keeps the
    # main export's job file whole.
    "$kicad_cli" pcb export gerbers --layers "$roles" --output "$out/flex-layers/" "$pcb" >>"$log" 2>&1
    mv "$out/flex-layers/"*.gbr "$out/gerbers/" && rm -rf "$out/flex-layers"
    roles=",$roles"
  fi
  # An enabled role layer with nothing on it would reach the fab as an empty Gerber: leave it out.
  # Only the fixed role names of craft/rules.toml (CRAFT-201) come back, one per line.
  "$py3" -P "$flexfab" "$pcb" --empty-roles | while IFS= read -r empty; do
    case "$empty" in
      [FB].Stiffener.PI|[FB].Stiffener.FR4|[FB].Stiffener.Steel|Bend.Lines|[FB].Shield)
        rm -f -- "$out/gerbers/$name-$(printf %s "$empty" | tr . _).gbr" ;;
      *) echo "fab-package.sh: unexpected role $empty" >&2 ;;
    esac
  done
  "$kicad_cli" pcb export pdf --layers "Edge.Cuts,User.Drawings$roles" --include-border-title --scale 0 --mode-single --output "$out/$name-flex-drawing.pdf" "$pcb" >>"$log" 2>&1
  "$py3" -P "$flexfab" "$pcb" --table > "$out/$name-flex-table.txt" || true
fi
echo "== Paste without the parts not fitted, board facts"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
# KiCad's Python is 3.9 (no -P): -I keeps the script's folder and the user's site out of sys.path.
if ! "$kicad_py" -I "$here/pcb/fab/board.py" "$pcb" "$work" ${variant:+--variant "$variant"} >>"$log" 2>&1; then
  echo "fab-package.sh: the board step failed with KiCad's Python ($kicad_py); see $log" >&2
  exit 1
fi
# Same naming as the main export above (KiCad's default extensions): the two files replace its paste layers.
"$kicad_cli" pcb export gerbers --layers F.Paste,B.Paste --output "$work/paste/" "$work/$name.kicad_pcb" >>"$log" 2>&1
for f in "$work/paste/$name-F_Paste".* "$work/paste/$name-B_Paste".*; do
  [ -f "$out/gerbers/$(basename "$f")" ] || { echo "fab-package.sh: unexpected paste file $f" >&2; exit 1; }
  mv "$f" "$out/gerbers/"
done
(cd "$out/gerbers" && zip -q -r "../$name-gerbers.zip" .)
echo "== Pick and place"
"$kicad_cli" pcb export pos ${variant:+--variant "$variant"} --format csv --units mm --side both --exclude-dnp --output "$out/$name-pos.csv" "$pcb" >>"$log" 2>&1
echo "== BOM"
"$kicad_cli" sch export bom ${variant:+--variant "$variant"} --exclude-dnp \
  --fields 'Reference,${QUANTITY},Value,Footprint,Manufacturer,MPN,Distributor PN' \
  --labels 'Designator,Quantity,Value,Package,Manufacturer,Manufacturer Part Number,Distributor Part Number' \
  --group-by 'Value,Footprint,MPN' --output "$out/$name-bom.csv" "$sch" >>"$log" 2>&1
if ! awk -F'","' 'NR>1 && ($6=="" || $5=="") {bad=1} END {exit bad}' "$out/$name-bom.csv"; then
  echo "WARNING: some BOM lines have no Manufacturer or MPN; turn-key assembly needs both." >&2
fi
echo "== Documents and 3D"
"$kicad_cli" sch export pdf --output "$out/$name-schematic.pdf" "$sch" >>"$log" 2>&1
"$kicad_cli" pcb export pdf --layers F.Fab,Edge.Cuts --mode-single --output "$out/$name-assembly-top.pdf" "$pcb" >>"$log" 2>&1
"$kicad_cli" pcb export pdf --layers B.Fab,Edge.Cuts --mode-single --mirror --output "$out/$name-assembly-bottom.pdf" "$pcb" >>"$log" 2>&1
"$kicad_cli" pcb export step --output "$out/$name.step" "$pcb" >>"$log" 2>&1 || echo "WARNING: STEP export failed (missing 3D models?)" >&2
"$kicad_cli" pcb export ipc2581 --output "$out/$name.xml" "$pcb" >>"$log" 2>&1 || echo "WARNING: IPC-2581 export failed" >&2
echo "== Fab notes and stack-up"
if [ -n "$stackup" ]; then
  "$py3" -P "$here/pcb/fab/stackdraw.py" "$stackup" "$out/$name-stackup.svg" --title "${title:-$name}" >>"$log"
fi
flexdoc=""
if [ "$flex" = 1 ]; then
  flexdoc="$work/flex.json"
  "$py3" -P "$flexfab" "$pcb" > "$flexdoc" || true
fi
"$py3" -P "$here/pcb/fab/notes.py" --facts "$work/board-facts.json" --rev "$rev" ${notes:+--notes "$notes"} \
  ${stackup:+--stackup "$stackup" --stackup-file "$name-stackup.svg"} ${flexdoc:+--flex "$flexdoc"} > "$out/$name-fab-notes.md"
echo "== Interactive HTML BOM"
"$kicad_py" -m InteractiveHtmlBom.generate_interactive_bom --no-browser --dest-dir "$out" --name-format "%f-ibom" "$pcb" >>"$log" 2>&1 \
  || echo "WARNING: Interactive HTML BOM failed (install it with env/setup.sh)" >&2
{
  echo "Fab package: $name"
  echo "Source revision: $rev"
  echo "KiCad: $("$kicad_cli" version)"
  echo "Generated: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo
  (cd "$out" && find . -type f ! -name MANIFEST.txt ! -name kicad-cli.log | sort)
} > "$out/MANIFEST.txt"
echo "== Package ready: $out"
if [ "$json" = 1 ]; then
  # Each line a JSON string: backslash and quote escaped, control characters dropped.
  jstr() { tr -d '\000-\010\013-\037' | awk 'BEGIN { ORS = "" } { gsub(/\\/, "\\\\"); gsub(/"/, "\\\""); gsub(/\t/, "\\t"); printf "%s\"%s\"", (NR > 1 ? ", " : ""), $0 }'; }
  files="$(cd "$out" && find . -type f ! -name kicad-cli.log | sort | sed 's|^\./||' | jstr)"
  printf '{"schema": "opendap.fab-package/v1", "name": %s, "revision": %s, "out": %s, "files": [%s]}\n' \
    "$(printf '%s\n' "$name" | jstr)" "$(printf '%s\n' "$rev" | jstr)" "$(printf '%s\n' "$out" | jstr)" "$files" >&3
fi
