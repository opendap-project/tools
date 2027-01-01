# Route tool

- **Status:** draft
- **Tool:** `odw route` ([`bin/odw-route`](../../bin/odw-route), the engine in [`pcb/route/`](../../pcb/route/): `route.py` the command, `routeprofile.py` the profile, `specctra.py` the DSN and SES reader and writer, `dsn.py` the DSN rewrite, `ses.py` the session reader, `lengths.py` the length report, `install.py` the pinned router, `kicadboard.py` the KiCad side); KiCad 10's Python (pcbnew) for the board, Python 3.11 or later for the rest.

`odw route` routes a KiCad board with [Freerouting](https://github.com/freerouting/freerouting) (GPL-3.0) in stages and keeps the result as data. A routing run writes **route data**: the tracks and vias it added, in the board's own coordinates, with the digest of the placement it was routed against. A board's build applies route data to the placed board, so the routed board stays a generated file whose check is fast, while the autorouter, which is slow, runs only when the placement or the profile changes. Nothing in the tool names a board: the layers, vias, classes and stages are in the board's **route profile**.

## Commands

```sh
odw route install [--check]
odw route dsn BOARD PROFILE.toml [--stage S] [--wiring ROUTE.json] --out OUT.dsn
odw route run BOARD PROFILE.toml [--stage S] [--wiring ROUTE.json] --out ROUTE.json \
    [--passes N] [--heap 4g] [--max-minutes M] [--load-pause HIGH:LOW|off] [--keep DIR]
odw route apply BOARD ROUTE.json PROFILE.toml [--out OUT.kicad_pcb] [--keep-copper]
odw route merge OUT.json ROUTE.json...
odw route report ROUTE.json PROFILE.toml [--json]
```

| Command | What it does |
|---|---|
| `install` | Fetches the pinned Freerouting CLI ([`pcb/route/freerouting.toml`](../../pcb/route/freerouting.toml): version, URL and sha256 per platform, from the release's own checksums file) through core's verified fetch cache into `~/.cache/opendap/freerouting/<version>/`. The CLI build is a native executable and needs no JDK. `--check` installs nothing. `ODAP_FREEROUTING` names another executable |
| `dsn` | Exports the board's Specctra DSN with KiCad and rewrites it for the profile and stage (below). The board's `.kicad_pro` must sit beside it (same stem; without it KiCad exports every net in `kicad_default`, `input.invalid`); its `.kicad_dru` is read when present |
| `run` | `dsn`, then Freerouting under `nice -n 10` on one thread with the heap cap, then the session read back into route data. With `[confine]`, one Freerouting run per zone group (below), each with the earlier groups' copper protected. `--wiring` adds earlier stages' route data as protected copper. `--max-minutes` stops a run that takes longer (exit 1); `--load-pause HIGH:LOW` (8:6 by default, `off` to disable) starts the router only once the machine's 1-minute load is below LOW, suspends it (SIGSTOP) while the load is above HIGH and resumes it below LOW, for a shared machine |
| `apply` | Removes the board's tracks, vias and the zones an earlier apply wrote, `POUR_` and `ROUTE_` (unless `--keep-copper`) and writes the route data's: each segment at its width, each via as the profile's padstack, a via with a `stack` as one microvia per laser level at the same position. A through via of a net with no plane (the profile's, a zone on the board or in the route data) drops its unused inner pads. A track of a pour class becomes a zone `POUR_<net>` of the class's pour width along it (solid pad connection, islands removed); `--fill` fills every zone |
| `merge` | Joins route data of several stages; refuses files routed against different placements |
| `report` | Length, delay and via count per net, the profile's `[[match]]` groups and `[[cut]]` budgets checked; exit 1 when one fails. `run` checks the cut budgets too, over the earlier stages' copper (`--wiring`) and its own, and exits 1 (`route.cut`) after writing its route data |

Exit status: 0 done, 1 a check failed, the router did not finish or necked a track down beyond what its class allows (`route.neckdown`), 2 a usage, profile or tool error (`input.invalid`, `profile.invalid`, `kicad.failed`, `freerouting.missing`, `route.mixed`).

## The DSN rewrite

KiCad's export carries one through via with the net classes' single width and no planes. The rewrite:

1. Marks every copper layer that is not a signal layer as a power layer, so the autorouter does not route on it.
2. Replaces KiCad's via padstack with the profile's (a blind span is a padstack on every layer of its span) and sets the default width and clearance.
3. Gives each net class its layers (`use_layer`), vias (`use_via`), clearance and **widest width**: the class routes at its widest, and `ses.py` draws each track at the class's width on its layer, so narrowing on a layer only adds clearance.
4. Adds the planes and the keep-outs. A plane the board fills as a zone of its net on that layer goes in as that zone's islands, as KiCad fills it with the wiring so far (`run` fills a copy of the board first, `kicadboard.py islands`): over the whole outline it would tell the router that every via of the net reaches every other, while the other nets' copper on the layer cuts the fill into islands, and a connection between two islands would never be routed. A plane with no zone keeps the outline (or its polygon).
5. Keeps the stage's nets and the plane nets; the other nets' pads stay as obstacles.
6. Adds the copper of earlier stages: the stage's own nets as protected wiring, the other nets' as keep-outs on their layers (a polygon around each track segment, a circle of the via's pad on each layer of its span). Freerouting drops a wire or via whose net is not in the network and files net-less wiring under the plane net, so neither would hold that copper apart.
7. Holds every class to the board's own rules (below).

## The board's own rules

KiCad's DRC holds a track to more than the export carries, so `dsn` and `run` read them from the board's files (`boardrules.py`) and give them to the router:

- **Floors per class and layer.** The width is the board's minimum track width and the last `.kicad_dru` rule with a `track_width` minimum that matches a track of the class on the layer; the clearance is the largest any other item holds the track to (a track of its own classes, another signal track, a pad of each), from the last matching `clearance` rule, else the class's own `.kicad_pro` clearance, never under the board's minimum clearance.
- **Widths are the profile's.** A profile class drawn under its floor on one of its layers (its pour width for a pour class) is a profile error (`profile.invalid`, naming the class, layer and both widths); clearances rise to the floor. The default class routes at its floor when that is wider than `[default]`.
- **Reported.** `dsn` and `run` print on stderr the floor a Default track on F.Cu routes at, with the `.kicad_dru` rules counted (not only the `.kicad_pro` minimums), the copper-to-outline clearance, and how many `.kicad_dru` rules the router read.
- **Copper to the outline.** The largest of the project's copper-to-edge minimum, the `.kicad_dru` `edge_clearance` minimums and the clearance rules that hold only against `Edge.Cuts` becomes a keep-out band along every outline edge on every signal layer.
- **Neck-downs.** When routing stays incomplete, Freerouting 2.6.0 may neck tracks down (its auto-neckdown fallback, 0.15 mm, which its CLI cannot configure). The route data keeps the narrower width, since the router spaced the track for it, and marks it `neck_from_mm`; `run` counts them on stderr and stops (`route.neckdown`) for a track whose class has no `neck_mm` or that is narrower than `neck_mm` or the board's width floor.
- **Net classes reached the DSN.** A profile `[[class]]` the `.kicad_pro` does not name, or a profile with classes whose export has every net in `kicad_default`, is refused (`profile.invalid`). `dsn` and `run` print the nets of each class on stderr.

A `.kicad_dru` condition is evaluated as KiCad does for a track outside every rule area: `A.`/`B.` `Type`, `Layer`, `NetClass`, `NetName`, `hasNetclass()`, `isCoupledDiffPair()`, `intersectsArea()` and the like (false), `A.Parent != B.Parent` (two parts), with `&&`, `||`, `!` and `*`/`?` wildcards. A rule with a routing constraint (`track_width`, `clearance`, `edge_clearance`) whose condition no pass can read sets no floor, and stops `dsn` and `run` (`profile.invalid`, naming the rule and its condition) until the profile's `[[unread_rule]]` names it with the reason it may be left to KiCad's DRC; an `[[unread_rule]]` the board no longer has unread stops them too. Rules with other constraints (silk, courtyard, holes) are not the router's.

## Zone confinement

A zoned board keeps each net inside the zones its zone classes name (a net class per zone, as KiCad 10 lets a net carry several classes). With `[confine]`, `run` groups the stage's nets by their zone classes; a net with a shared class, or with no zone class, has no restriction. For each group, KiCad's polygon operations give the forbidden area on each layer: every rule area named with the prefix that is not one of the group's zones, minus the corridor areas, plus the `[[area_rule]]` areas the group's classes may not enter; every pad, grown by 0.05 mm, is cut out (Freerouting drops a keep-out that encloses a routable pin). Those polygons become the group's keep-outs. Groups run largest first. KiCad's own export turns every rule area into a keep-out whatever its restrictions; the rewrite drops them, and a power layer with no plane gets a wire keep-out over the board, so no wire runs on it.

## Route profile

Lengths in mm, in the board's KiCad coordinates (y down). `schema = "opendap.route-profile/v1"`.

| Key | Meaning |
|---|---|
| `copper_layers` | The board's copper layers, top to bottom (checked against the board) |
| `signal_layers` | The layers the autorouter routes on |
| `delay_ps_per_mm` | Delay per signal layer, for the report: a group that changes layers is matched in delay |
| `[default]` | `width_mm`, `clearance_mm`, `vias` (names) for nets of no profile class |
| `[[via]]` | `name`, `layers` (its span, two copper layers), `pad_mm`, `drill_mm`, optional `stack` (entries with `layers`, `pad_mm`, `drill_mm`: the microvias `apply` draws) |
| `[[class]]` | `name` (a KiCad net class; a net takes the first of its classes the profile has), `layers`, `width_mm` (one value or a table per layer), `clearance_mm` (one value or a table per layer: the DSN gives the class the least and a `layer_rule` for each layer that keeps more), `vias`, optional `pour_width_mm` (one value or per layer: the class is a pour class), optional `neck_mm` (the narrowest width the router may neck the class down to, under its narrowest width) |
| `pour_priority`, `pour_min_width_mm` | The zone priority and minimum fill width of the pours `apply` writes (10 and 0.1 mm by default) |
| `[[area_rule]]` | `area` (a rule area's name), optional `layers`, `allowed_classes`, `allowed_nets`, `kind` (`keepout`, `wire_keepout` or `via_keepout`): every other net keeps out of the area |
| `[[unread_rule]]` | `rule` (a `.kicad_dru` rule's name), `reason`: a reviewed routing rule the router cannot read, left to KiCad's DRC |
| `[[plane]]` | `net`, `layers`, optional `polygon_mm` (default: the islands of the board's zone of that net on each layer, else the board outline) |
| `[[keepout]]` | `layers`, `rect_mm` `[x0, y0, x1, y1]` or `polygon_mm` |
| `[confine]` | `prefix` (zone class and rule area prefix), `corridor` (the corridor rule areas' name), `shared` (classes with no restriction), `free_nets` (nets never confined, routed with the planes) |
| `[[stage]]` | `name`, `nets` (patterns on net names, or `class:<name>`), optional `exclude`, optional `keepout` (as `[[keepout]]`, for this stage only), optional `planes` (default true: the plane nets route with the stage; false leaves them out, their pads obstacles, for a signal stage after the planes are connected); or `names` (exact net names) |
| `[[match]]` | `name`, `nets` (patterns), optional `reference` (patterns), `max_skew_mm`, `max_length_mm`, `max_vias`, `min_members` |
| `[[cut]]` | A segment several stages share (a shield frame's land, a corridor between packages): `name`, `from` and `to` (KiCad mm), `capacity` (tracks per layer, from the board's own study; every crossing takes a place, so a net that goes over and back takes two), optional `nets` (per layer, the net patterns that may cross there; the others must cross on another layer), `reason` (what the cut is and where its capacity comes from) |

## Pour classes

Copper that a product rule sizes wider than the parts it joins (a battery path, a supply input) is a **pour**: the autorouter routes the class at its routing width and clearance, which keep a corridor free, and `apply` replaces each of its routes with a zone of the pour width along the route. The fill keeps clear of every other net's copper, so a pour narrows where other copper passes and never loses the corridor the route kept.

## Route data

`schema = "opendap.route/v1"`: `tracks` (each `net`, `layer`, `width_mm`, `points`, `pour_width_mm` for a pour class, and `neck_from_mm` for a track the router necked down: its `width_mm` is the router's narrower width, the class's width is `neck_from_mm`), optional `zones` (each `net`, `layer`, `polygon_mm`: one ring or a list of rings, optional `name`, `priority`, `min_width_mm`: plane areas a scripted stage draws, written as zones `ROUTE_<name>`), `vias` (each `net`, `via` (a profile via name), `at`), `stage`, and `placement_digest`: the sha256 of every footprint's reference, position, rotation, side and pad nets, so a build can refuse route data routed against another placement.

## Limits

Freerouting routes no differential pairs and tunes no lengths: pairs, length-matched buses and dense escapes are routed by the board's own scripts (as route data or copper the board's build writes first) and protected in later stages. A net's reported length is the sum of its track segments, its route for a two-pin net.

## Tests

The fixture tests (`pcb/route/tests`) cover the pure-Python parts and run in the commit hook. `test_freerouting.py` runs a staged route of the tiny fixture through the pinned Freerouting and checks that the copper of a net outside the stage stays out of the session (no wire under the plane net) and that the route ends with no clearance violation. It is skipped, with the reason, when the pinned Freerouting is not installed (`odw route install`); `ODAP_REQUIRE_FREEROUTING=1` turns that skip into a failure, for a gate that must run it.
