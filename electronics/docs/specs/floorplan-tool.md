# Floorplan tool

- **Status:** draft
- **Tool:** `odw pcb floorplan` ([`bin/odw-pcb`](../../bin/odw-pcb), the engine in [`pcb/floorplan/`](../../pcb/floorplan/): `floorplan.py` the command, `geometry.py` and `budget.py` the area budget, `board.py` the study board); KiCad 10's Python (pcbnew) for the board, Python 3.9 or later for the rest.

A floorplan study divides a board into zones and checks that the parts each zone holds fit it, per board side and height class, before any placement. `odw pcb floorplan` reads the study's data and writes its two results: the area budget and a KiCad study board with the outline, the zones and corridors as named rule areas, the product's rule areas, height areas and labels, the parts whose position the product fixes, and the mounting holes. Nothing in the tool names a board: every value is in the configuration, with its source.

## Command

```sh
odw pcb floorplan [--json] [--dry-run] [--out DIR] CONFIG.toml
```

It writes into `DIR` (default: the configuration's folder) `<name>.result.json`, `<name>.kicad_pcb`, `<name>.kicad_pro` and `<name>.kicad_dru` (a copy of the configuration's `dru`). `--json` prints `opendap.pcb-floorplan/v1` (`outputs`, `budget`); `--dry-run` names the outputs and writes nothing. Footprints come from `ODAP_KICAD_LIB_DIR`, else `${ODAP_LIBS_DIR}/kicad`; the wrapper sets `ODAP_LIBS_DIR` from the libs release the component's `component.toml` pins (D-LIBS-PIN) when neither is set. KiCad's id generator is seeded (`seed`) and the board is built in a fixed order (outline, zones, corridors, rule areas, graphics, zone labels, parts, holes), so the same configuration writes the same files. Exit status: 0 written, 2 a usage, configuration, libs or KiCad error (`input.invalid`, `config.invalid`, `libs.not_found`, `kicad.not_found`).

## Configuration

Lengths in mm. The frame is the board's device frame: origin at the board centre, +y towards the top edge, drawn in KiCad at `origin` with KiCad's y pointing down. A rectangle is `[x0, y0, x1, y1]`.

| Key | Type | Meaning |
|---|---|---|
| `name` | string | Output file stem |
| `copper_layers` | integer | Copper layer count of the study board |
| `outline` | `[width, height]` | The board outline, centred |
| `origin` | `[x, y]` | KiCad position of the board centre |
| `front_layers` | array | The copper layers counted as the front side (`front`, `inner_back`) |
| `dru` | string | The `.kicad_dru` copied beside the board, relative to the configuration |
| `seed`, `edge_width` | number | KiCad's id seed (default 2); outline line width (default 0.05) |
| `holes`, `hole_diameter`, `hole_keepout` | array, number, number | Mounting holes `[x, y]` (non-plated, `H1`…), their diameter (default 2.2) and the half-size of the square ring each takes out of the zone areas |
| `pocket` | rectangle | The back area under the battery pocket; the rest of a zone's back is its band |
| `zone_labels` | `{ layer, size }` | Each zone's name at its first rectangle's centre (optional) |
| `[zones]` | `NAME = [{ rect, layers }]` | Rule areas `ZONE_<NAME>`; `layers` absent (every copper layer), `front`, `back`, `not_back` (every layer but the back) or `inner_back` (every layer but the front ones) |
| `[corridors]` | `name = rectangle` | Rule areas `ZONE_CORRIDOR` on every layer: where a net of one zone may cross another |
| `[[area]]` | `name`, `rect`, `layers` | Other rule areas, `layers` as for zones or a list of layer names |
| `[[graphic]]` | `kind = "rect"` (`rect`, `layer`, `width`) or `"text"` (`x`, `y`, `text`, `layer`, `size`) | Height areas and labels on user layers; other keys (a `label`) are notes |
| `[[part]]` | `ref`, `lib`, `footprint`, `x`, `y` or `edge`, `rot`, `side`, `fields`, `net` | A placed footprint from libs `kicad/footprints/<lib>.pretty`. `side = "B"` flips it. `edge = "bottom"` or `"top"` instead of `y`: the rotation whose pads sit farthest from that edge, then its courtyard set on it. Each part is one net (`net`, default `P_<ref>`) |
| `[groups]` | `name = [ref, …]` | Named sets of parts a budget item can count |
| `[budget]` | `factor`, `factor_edge`, `passives`, `passive_share`, `[budget.zones]` | The area budget below |
| `[project]` | table | The study board's `.kicad_pro` content after its `meta` (design settings, net classes) |

## Area budget

Each zone of `[budget.zones]` lists items `{ item, class, area | refs | group }`: an estimate in mm² (`area`), or the courtyard bounding boxes of placed parts (`refs`, or the parts of a `group`). Classes: `F` (front, or anywhere low), `B` (back, under the pocket or in the bands), `T` (tall, bands only), `E` (edge parts). Each zone also gets `passives × passive_share[zone]` as class `F`. A zone's need is its courtyards times `factor` (`factor_edge` for `E`). Placement: `T` and `E` in the band, `B` on the back, `F` on what the back has left, then on the front. Per zone the result gives the items, the courtyards per class, the board need, the front and back areas (holes taken out), the back split into pocket and band, and the use of the band, the back and the front in percent; then the total need against both sides of the outline. The result is written with sorted keys, so it compares as text.
