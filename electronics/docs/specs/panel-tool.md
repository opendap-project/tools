# Panel tool

- **Status:** draft
- **Tool:** `odw pcb panel` ([`bin/odw-pcb`](../../bin/odw-pcb), the engine in [`pcb/panel/`](../../pcb/panel/): `panel.py` the command, `plan.py` the plan, `build.py` and `tabsplugin.py` the panel board); Python 3.11 for the plan, KiCad 10's Python with [KiKit](https://github.com/yaqwsx/KiKit) 1.8.1 (pinned in `env/setup.sh`) for the board.

A production panel holds copies of a board between break-away rails, joined to them by tabs that are broken after assembly. Where a tab may sit depends on the board: a tab breaks the laminate next to it, so it keeps away from parts close to the edge and further still from ceramic capacitors, which crack under that stress. `odw pcb panel` reads the board facts and the panel's data, finds the free spans of every edge, places the tabs, lays out the boards and rails, checks the plan and writes it as an evaluation matrix; with `--build` it draws the panel with KiKit and exports its Gerbers and drill files. Nothing in the tool names a board: every value is in the configuration, with its source.

## Command

```sh
odw pcb panel [--check] [--json] [--build DIR] PANEL.toml
```

It writes `<name>.results.md` beside the configuration: the free spans and tabs per edge, the layout and the checks. `--check` writes nothing and exits 1 when that file is not what the data gives. `--json` prints `opendap.pcb-panel-plan/v1` (`spans`, `tabs`, `layout`, `checks`). `--build DIR` writes `<name>.plan.json`, `<name>.kicad_pcb` (with its project files) and `gerbers/` (every layer and the drill files, kicad-cli) into `DIR`; KiKit is imported from KiCad's Python, or from `ODAP_KIKIT_DIR` when set. `odw pcb fab --panel PANEL.toml` runs `--check --build` into the package's `panel/`. Exit status: 0 written or current, 1 a check fails or the matrix is stale, 2 a usage, configuration or build error (`config`, `build`).

## Configuration

Lengths in mm. The frame is the board facts' frame: origin at the board centre, +y towards the top edge. A position along an edge is y on the left and right edges and x on the top and bottom ones.

| Key | Type | Meaning |
|---|---|---|
| `max_mm` | `[width, height]` | The largest panel the fab takes |
| `[panel]` | `name`, `board`, `facts` | Output stem; the board's `.kicad_pcb` and its facts (`odw pcb fab`'s board facts: `board.outline`, `board.corner_radius_mm`, `parts[].ref` and `parts[].box`), relative to the configuration |
| `[rules]` | `min_span_mm`, `mlcc_mm`, `part_mm`, `mlcc_prefixes`, `skip_prefixes`, `mlcc_source` | A span shorter than `min_span_mm` carries no tab; no part whose reference starts with an `mlcc_prefixes` entry within `mlcc_mm` of the tab (a circle round the part's box); no other part within `part_mm` of the edge; references starting with a `skip_prefixes` entry (mounting holes, fiducials) are ignored. `mlcc_source` is the requirement the distance comes from, printed in the matrix |
| `[tabs]` | `width_mm`, `counts`, `fillet_mm` | Tab width; tabs per edge (`{ left = 2, right = 2 }`); KiKit's fillet (default 0) |
| `[boards]` | `rows`, `cols`, `space_mm` | The grid and the gap between boards |
| `[rails]` | `sides`, `width_mm` | `lr` (left and right) or `tb` (top and bottom), and their width |
| `[cuts]` | `drill_mm`, `spacing_mm`, `offset_mm`, `prolong_mm` | Mouse bites: hole diameter, pitch, offset into the board, extension past the tab |
| `[fiducials]` | `hoffset_mm`, `voffset_mm`, `copper_mm`, `opening_mm` | KiKit's three rail fiducials: offset from the panel corner, copper dot and mask opening |
| `[tooling]` | `hoffset_mm`, `voffset_mm`, `diameter_mm` | KiKit's four corner tooling holes |
| `mill_radius_mm` | number | The router's radius for inner corners (default 0) |

## The plan

For each edge, the span runs from one corner's radius to the other's. Each part (not skipped) blocks part of it: a part whose reference marks it as an MLCC, at a distance d under `mlcc_mm` from the edge, blocks its box's projection widened by the square root of `mlcc_mm`² − d² on each side; any other part within `part_mm` of the edge blocks its box's projection. What is left, in pieces of at least `min_span_mm`, are the free spans.

An edge's tabs go one at a time to the span with the most length per tab, and within a span they divide it evenly. An edge with tabs and no span, or a span too short for its tabs, is a configuration error.

The boards sit on a grid centred on the panel; the rails run the length of the grid on the two sides. The checks: the panel within `max_mm`, and every tab inside a free span.

## The board

`build.py` runs KiKit's panelization with a preset built from the configuration: the grid layout, the tabs from the plan through a KiKit tabs plugin (`tabsplugin.PlanTabs`, one tab annotation per planned tab on every board), mouse-bite cuts, rails, three fiducials and four tooling holes. The panel board keeps the source board's layers, stackup and design rules.

## Tests

`python3 -m unittest discover tests` from `pcb/panel/`: spans, tabs, layout, checks and the probe fixture's matrix (no KiCad). The KiKit build is exercised by `--build` on a real board.
