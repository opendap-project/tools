# Probe-access tool

- **Status:** draft
- **Tool:** `odw pcb probe` ([`bin/odw-pcb`](../../bin/odw-pcb), the engine in [`pcb/probe/probe.py`](../../pcb/probe/probe.py)); Python 3.11, standard library and core's S-expression model, no KiCad.

A flying-probe net test (opens and shorts) needs every net to reach a pad the probe can land on. `odw pcb probe` reads a board and a probe configuration and lists, for every net, the pads it can be probed on, or why none qualifies. It applies to a rigid board and to a flex: on a flex the probe presses on the polyimide, so a target lies over a stiffener and away from the bends. Nothing in the tool names a board: what a target is lives in the configuration, with its source.

## Command

```sh
odw pcb probe BOARD.kicad_pcb --config PROBE.toml [--out DIR] [--json]
```

`--out` writes `probe.csv` and `probe.md` (one row per net: state, targets, why). `--json` prints `nets`, `fail` and `rows`. Exit status: 0 every net reaches a target, 1 a net does not, 2 a usage or configuration error.

## Configuration (`opendap.probe/v1`)

| Key | Type | Meaning |
|---|---|---|
| `schema` | string | `opendap.probe/v1` |
| `sides` | list | The sides the probe reaches, `F` and/or `B`; a through-hole pad counts on either |
| `min_target_mm` | number | The smallest pad dimension the probe lands on |
| `min_target_source` | string | Where `min_target_mm` comes from (printed in `probe.md`) |
| `targets` | list | Shell patterns on the footprint's name without its library; only their pads are targets (passives, test pads, connector contacts: not pads under a part's body) |
| `stiffened` | boolean | A flex: a target lies over a stiffener on the opposite face and under none on its own |
| `every_pad` | boolean | Every pad of a net must be a target (the opens test of a bare board, which probes each land), not only one (default false) |
| `bend_margin_mm` | number | No target inside a bend zone (a rule area named `BEND...`) or within this distance of one |

Stiffeners are the closed shapes (rectangle, polygon, circle) on the layers whose user name carries `Stiffener`, drawn on the board or in a footprint, their face from the name's prefix (`F.` or `B.`, the flex role layers of the craft standard §14). Nets without a name and KiCad's `unconnected-` nets are left out; a part marked not fitted is left out.

## The check

For each pad on a named net, in order: its footprint matches `targets`; its smaller dimension is at least `min_target_mm`; it is on a probed side; with `bend_margin_mm`, its centre is not inside or within the margin of a bend zone; with `stiffened`, no stiffener on its own face covers its centre and a stiffener on the opposite face lies under it. A net passes when one of its pads passes every step, or with `every_pad` when all of them do; a failing net lists each of its pads with the first step it failed.

## Tests

`python3 -m unittest discover tests` from `pcb/probe/`: a fixture flex (`tests/fixtures/flex.kicad_pcb`, hand-written) with a stiffener, a bend zone, a passive on the stiffener, one in the bend's margin, a BGA ball and an 0201 on the stiffener's own face, against `tests/fixtures/flex.toml`: each rule, one good target enough, `every_pad`, KiCad 10's `(net "NAME")` pads, the JSON summary and the exit status.
