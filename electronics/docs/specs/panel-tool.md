# Panel tool

- **Status:** draft
- **Tool:** `odw pcb panel` ([`bin/odw-pcb`](../../bin/odw-pcb), the engine in [`pcb/panel/`](../../pcb/panel/): `panel.py` the command, `plan.py` the plan, `build.py`, `tabsplugin.py` and `coupons.py` the panel board); Python 3.11 for the plan, KiCad 10's Python with [KiKit](https://github.com/yaqwsx/KiKit) 1.8.1 for the board.
- **KiKit:** pinned with its dependencies and their hashes in [`pcb/panel/kikit-requirements.txt`](../../pcb/panel/kikit-requirements.txt), compiled for KiCad's bundled Python 3.9 and installed there by `env/setup.sh` (`pip --require-hashes`); not in the tools root's uv lock, whose project runs on another Python. KiKit 1.8.1 with KiCad 10: verified by test on KiCad 10.0.7 (`tests/test_build.py`), not stated in KiKit's release notes.

A production panel holds copies of a board between break-away rails, joined to them by tabs that are broken after assembly. Where a tab may sit depends on the board: a tab breaks the laminate next to it, so it keeps away from parts close to the edge and further still from ceramic capacitors, which crack under that stress. `odw pcb panel` reads the board facts and the panel's data, finds the free spans of every edge, places the tabs, lays out the boards and rails, places a TDR coupon per impedance class on the rails, checks the plan and writes it as an evaluation matrix; with `--build` it draws the panel with KiKit and exports its Gerbers and drill files. Nothing in the tool names a board: every value is in the configuration, with its source.

## Command

```sh
odw pcb panel [--check] [--json] [--build DIR] PANEL.toml
```

It writes beside the configuration `<name>.results.md`, the free spans and tabs per edge, the layout, the coupons and the checks, and `<name>.tabs.json` (`opendap.pcb-panel-tabs/v1`: `tabs` and, per tab, the `BREAK_TAB` area's `polygon` in the board frame), for the board's generator to draw as rule areas. `--check` writes nothing and exits 1 when either file is not what the data gives. `--json` prints `opendap.pcb-panel-plan/v1` (`spans`, `rejected`, `tabs`, `support`, `layout`, `coupons`, `omitted`, `checks`). `--build DIR` writes `<name>.plan.json`, `<name>.kicad_pcb` (with its project files) and `gerbers/` (every layer and the drill files, kicad-cli) into `DIR`; KiKit is imported from KiCad's Python. `odw pcb fab --panel PANEL.toml` runs `--check --build` into the package's `panel/`. Exit status: 0 written or current, 1 a check fails or the matrix is stale, 2 a usage, configuration or build error (`config`, `build`).

## Configuration

Lengths in mm. The frame is the board facts' frame: origin at the board centre, +y towards the top edge. A position along an edge is y on the left and right edges and x on the top and bottom ones.

| Key | Type | Meaning |
|---|---|---|
| `max_mm` | `[width, height]` | The largest panel the fab takes |
| `[panel]` | `name`, `board`, `facts` | Output stem; the board's `.kicad_pcb` and its facts (`odw pcb fab`'s board facts: `board.outline`, `board.corner_radius_mm`, `parts[].ref` and `parts[].box`), relative to the configuration |
| `[rules]` | `min_span_mm`, `mlcc_mm`, `part_mm`, `mlcc_prefixes`, `skip_prefixes`, `mlcc_source`, `tab_pitch_max_mm`, `tab_pitch_source` | A span shorter than `min_span_mm` carries no tab; no part whose reference starts with an `mlcc_prefixes` entry within `mlcc_mm` of the tab (a circle round the part's box); no other part within `part_mm` of the edge; references starting with a `skip_prefixes` entry (mounting holes, fiducials) are ignored. `mlcc_source` is the requirement the distance comes from, printed in the matrix. `tab_pitch_max_mm` (optional) is the longest stretch of outline allowed between neighbouring tabs, with its source; `tab_pitch_level` is the verdict when it is exceeded, `fail` (default) or `warn` for a source that only recommends it (a warning does not change the exit status) |
| `[tabs]` | `width_mm`, `counts`, `fillet_mm` | Tab width; tabs per edge (`{ left = 2, right = 2 }`); KiKit's fillet (default 0) |
| `[boards]` | `rows`, `cols`, `space_mm` | The grid and the gap between boards |
| `[rails]` | `sides`, `width_mm` | `lr` (left and right) or `tb` (top and bottom), and their width |
| `[cuts]` | `drill_mm`, `spacing_mm`, `offset_mm`, `prolong_mm` | Mouse bites: hole diameter, pitch, offset into the board, extension past the tab |
| `[fiducials]` | `hoffset_mm`, `voffset_mm`, `copper_mm`, `opening_mm` | KiKit's three rail fiducials: offset from the panel corner, copper dot and mask opening |
| `[tooling]` | `hoffset_mm`, `voffset_mm`, `diameter_mm` | KiKit's four corner tooling holes |
| `mill_radius_mm` | number | The router's radius for inner corners (default 0) |
| `[coupons]` | `stackup`, `classes`, `omit`, `length_mm`, `end_mm`, `gap_mm`, `keep_mm`, `pitch_mm`, `via_mm`, `clearance_mm`, `plane_mm` | Optional. TDR coupons for the named `[[class]]` entries of an `odw stackup` TOML (relative to the configuration); `omit` names each class left without a coupon with its reason (`class = "reason"`), and a class in neither fails the check; the length between the probe vias, the plane beyond them, the gap between coupons, the length kept clear at each rail end (fiducials, tooling holes), the pitch from a signal via to its ground via, the vias' `[drill, pad]`, the planes' clearance to other nets, and the planes' width across the rail |

## The plan

For each edge, the span runs from one corner's radius to the other's. Each part (not skipped) blocks part of it: a part whose reference marks it as an MLCC, at a distance d under `mlcc_mm` from the edge, blocks its box's projection widened by the square root of `mlcc_mm`² − d² on each side; any other part within `part_mm` of the edge blocks its box's projection. What is left, in pieces of at least `min_span_mm`, are the free spans.

A tab's `BREAK_TAB` area is its length on the outline grown by `mlcc_mm` into the board: a rectangle `mlcc_mm` deep with a quarter disc at each end (8 segments each). A part's box meets it exactly when the part lies within `mlcc_mm` of the tab, so a design rule that holds a capacitor in the area `mlcc_mm` from the edge checks on the board what the span search assumed.

The matrix lists, for every edge, each stretch that carries no span and why: the corner radius, the parts that block it (each reference with its rule), or a free stretch shorter than `min_span_mm`. With `tab_pitch_max_mm`, the support check walks the outline's rectangle from tab to tab (centre to centre, corners not rounded off) and compares the longest stretch with it.

An edge's tabs go one at a time to the span with the most length per tab, and within a span they divide it evenly. An edge with tabs and no span, or a span too short for its tabs, is a configuration error.

The boards sit on a grid centred on the panel; the rails run the length of the grid on the two sides. The checks: the panel within `max_mm`, every tab inside a free span, every tab's far end on a rail or, on the sides without one, inside a free span of the next board's facing edge (the boards are identical and turned the same way; a tab with no next board joins nothing and fails), the outline between neighbouring tabs within `tab_pitch_max_mm` when given, and, with `[coupons]`, every coupon on a rail and every class of the stack-up covered.

A coupon's geometry comes from its stack-up class: the signal layer (`L1` is `F.Cu`, the last copper layer `B.Cu`, `Ln` between them `In(n−1).Cu`), the width, a pair's gap, the reference layers, and for a class whose reference is not the next layer, the layers between cut out under the line by `cutout_um` (a class without it is an error), with a same-layer ground pour at `coplanar_gap_um` when given. The coupons follow one another down the first rail from its top, `keep_mm` from each end, then the second rail.

## The board

`build.py` runs KiKit's panelization with a preset built from the configuration: the grid layout, the tabs from the plan through a KiKit tabs plugin (`tabsplugin.PlanTabs`, one tab annotation per planned tab on every board), mouse-bite cuts, rails, three fiducials and four tooling holes. The panel board keeps the source board's layers, stackup and design rules. `coupons.py` then draws each coupon with pcbnew: the line (a pair with 45° jogs to its vias) between two probe vias, a ground via on each side at `pitch_mm`, the reference planes (net `TDR_GND`), the cut-out layers, the coplanar pour and the class name on the front silkscreen, and fills only those planes.

## Tests

`python3 -m unittest discover tests` from `pcb/panel/`: spans, rejected stretches, tabs, support, layout, checks, coupon geometry, placement and class coverage, and the probe fixture's matrix (no KiCad); `tests/test_build.py` draws the probe fixture's panel (`b.kicad_pcb`, four layers) with KiKit and checks its size, coupons and Gerbers, so a KiKit or KiCad change that breaks the build fails; it is skipped without KiCad and fails when KiKit is missing from KiCad's Python. The KiKit build is exercised by `--build` on a real board.

## Open items

A flex circuit does not fit the tool yet; a flex board is delivered in the fab's own array until these exist:

- **Board facts for a flex.** The plan reads `odw pcb fab`'s board facts (outline, corner radius, part boxes); a flex project has none.
- **Polygon outlines.** The plan walks the four edges of a rounded rectangle; a flex outline (a head, a neck, a tail) needs the spans found along any polygon or arc outline.
- **Tab sites with flex keep-outs.** Besides parts and capacitors, a tab on a flex keeps away from stiffeners, coverlay openings, bend areas and contact fingers (a connector tail).
- **Laser-cut tabs.** Mouse bites are drilled and break rigid laminate; a flex array is held by cut tabs, drawn on the outline layer without holes.
- **A carrier or frame.** A flex array is often assembled on a carrier or in a stiffened frame; the panel would carry its outline and tooling holes.
- **The fab's figures.** The assembly house publishes no flex array rules (tab width, spacing, frame width); the configuration needs them, with their source, before a flex panel can be checked.
