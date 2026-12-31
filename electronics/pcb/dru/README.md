# Composed KiCad rule files

A KiCad project reads one `<project>.kicad_dru`. OpenDAP composes it from a fab rule set (libs' `kicad/design-rules/`, at the release the component pins, reached as `${ODAP_LIBS_DIR}`) and the board's product rules. The sources are listed, in order, in a manifest next to the project:

```toml
# hardware/t1-board.dru.toml
version = 1
sources = [
  "${ODAP_LIBS_DIR}/kicad/design-rules/pcbway-hdi/pcbway-hdi.kicad_dru",
  "hardware/rules/t1-board.kicad_dru",
]
```

Paths are relative to the component's folder: the repository root, or, in a root that merged several components (the `t1` root's `board/`), the nearest folder above the manifest from which every source resolves. A source that starts with `${ODAP_LIBS_DIR}/` is read from the libs release the component pins (`component.toml`, `[consumes] libs = "vX.Y.Z"`, D-LIBS-PIN): the workspace's one libs checkout (`ODAP_LIBS_DIR`, else the libs row of the workspace manifest), which must be at that tag ([`../consumes.py`](../consumes.py)); the composed file names such a source by the variable, so it is the same on every machine. The composed file has `(version 1)` once, then each source's rules, each block preceded by a comment with the source path and its sha256; two rules with the same name are an error. `compose.py compose MANIFEST` writes it (`--dry-run` composes and names the file, writing nothing) and `compose.py check [--json] [MANIFEST…]` verifies it; with no manifest, `check` covers every `*.dru.toml` in the repository. Python 3.11 or later, standard library only.

A manifest may add `board_setup = true`: it then also owns the Board Setup minimums of `<project>.kicad_pro` beside it ([`boardsetup.py`](boardsetup.py)). KiCad checks those minimums on every item, whatever the custom rules say, so each is set to the lowest value the fab rules (the manifest's first source) give its constraint in any rule, microvia and other drills apart by the rule's `Via_Type == 'Micro'` condition, and 0 where the fab rules set none: a craft or product rule that covers only some items (silk to pads) is no floor for every item. `compose` writes them when they differ, and `check` reports each that is off the floor (`board_setup.stale` in `--json`). A project file that another generator owns takes the same values from `boardsetup.minimums`.

The same engine is the maintainers' `odw dru compose|check` (`electronics/bin/odw-dru`, declared in `electronics/tools.toml`) and the shared `kicad-dru-composed` pre-commit hook, so the tool and the hook never disagree; one test suite covers both: from this folder, `python3 -m unittest discover tests`.

## Rule-set test boards

A fab rule set is proven by its test board: one failing and one passing object per rule, each sized from the rule's own value, and KiCad's DRC must fire every rule exactly as expected and nothing else. The board is data, `<set>/test/testboard.toml` (`opendap.dru-testboard/v1`, format in [`boards.py`](boards.py)'s help): `[[board]]` entries (name, copper layers, Board Setup mask values, net classes, a `{prefix}` for sets with variants), `[values]` read from the rules file (`{rule, constraint, offset}`, `{value, scale, offset}`), and `[[row]]`s, either a fixture of [`testboard.py`](testboard.py) (`track_width`, `via_drill`, `mask_web`, …) or a drawn row (`kind = "draw"`: text, line, track, via, footprint and rule-area shapes for the fail and the pass column, with the rule, Board Setup check and counts it must raise). `<name>.kicad_dru` beside the file links to the set's rules file; the board is written beside it as `<name>.kicad_pcb`, `.kicad_pro` and `.expected.json`.

- `odw dru board --check [TESTBOARD.toml…]` checks the data without KiCad: the schema, every rule name in the rules file and every rule with a row, and the committed `expected.json` as the rows give it (with no file, every tracked `*/test/testboard.toml`; none found fails, so a moved `test/` folder cannot pass silently). It is the shared `dru-testboards` hook, on changes to `kicad/design-rules/**/*.{kicad_dru,toml,json}`.
- `odw dru board TESTBOARD.toml…` writes the boards with KiCad's Python ([`boardbuild.py`](boardbuild.py): `$KICAD_PYTHON`, else KiCad.app's), which makes the same `TestBoard` calls in the same order for every row; `TestBoard` seeds KiCad's UUIDs, so an unchanged rule set gives unchanged files.
- `odw dru test TESTBOARD.toml…` regenerates each board in a temporary folder, compares it byte for byte with the committed files, and runs [`drctest.py`](drctest.py) on it: `kicad-cli pcb drc` against `expected.json`, every rule firing as often as expected and at the severity its quality level gives (error for Q0–Q1, warning for Q2–Q4 or an UNVERIFIED value), no other violation and nothing in the pass column. It runs KiCad, by hand, under the load rules; never in a commit hook.

### Product rule tests on TestBoard

A product whose rules need more than rows (net classes, product layers, its own project settings) writes its test board in Python on `TestBoard`. Its public API is the drawing helpers (`net`, `label`, `footprint`, `pad`, `track`, `via`, `text`, `silk_line`, `rule_area`, the margin `v`), the rows (`add_row` and the fixtures in [`testrows.py`](testrows.py)), `add_net_class`, `rule`, `save` and the overridable `write_project`; [`tests/test_testboard_surface.py`](tests/test_testboard_surface.py) pins their names and parameters. The old private names (`_track`, `_via`, …) forward to them and are deprecated, to be removed in a later tag; an override must use the public name.

The product imports `TestBoard` from this folder **in the tools checkout its component pins**, never the live one: a component that lists `tools` under `[consumes]` in its `component.toml` reaches it through its `consumes.dir("tools")` (ODAP_TOOLS_DIR when set, else the workspace's tools checkout at the pinned tag or its pinned worktree `.state/pins/tools@<tag>`), and adds `<that>/electronics/pcb/dru` to `sys.path`. It checks its boards with `odw dru test BOARD.kicad_pcb…` (from tools v0.5.32): given boards instead of `testboard.toml` files, the command runs only the DRC check, `drctest.py` against the `.kicad_dru` and `.expected.json` the product's script wrote beside each board, and it runs the `drctest.py` of the tools release the board's component pins (ODAP_TOOLS_DIR when set, else `[consumes] tools`), handing the run over once to that checkout as `odw sch` does. A pinned release older than v0.5.25 has no `drctest.py` and is refused (`engine.missing`); boards and `testboard.toml` files in one call are refused too.

Tests: `python3 -m unittest discover tests` from this folder (the KiCad tests run with `ODAP_KICAD_TESTS=1`).
