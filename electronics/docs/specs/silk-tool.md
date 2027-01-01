# Silk-clearance tool

- **Status:** draft
- **Tool:** `odw pcb silk` ([`bin/odw-pcb`](../../bin/odw-pcb), the engine in [`pcb/silk/`](../../pcb/silk/)); Python 3.9 or later, standard library and core's S-expression model, no KiCad.

Stock lands draw silk narrower than the craft width and close to their own pads, and a routed board puts vias and neighbours' pads under it. `odw pcb silk` rewrites a board's footprint silk so that every stroke is at least 0.15 mm wide (CRAFT-05), stands 0.15 mm from every copper pad and via land on its side (CRAFT-07) and lies inside its footprint's courtyard, while each part keeps its pin-1 or polarity mark (CRAFT-13). It is a build step: a board generator runs it after placement and routing, so a moved via or part never leaves silk on copper.

## Command

```sh
odw pcb silk BOARD.kicad_pcb [--check]
```

It rewrites the board in place; `--check` writes nothing. Exit status: 0 the silk is current or was written, 1 with `--check` the silk would change, 2 a usage error or an unreadable board.

## What it does

For each footprint of the board (`board.py`), in the footprint's own frame:

| Step | Rule |
|---|---|
| Width | Every unfilled silk stroke at least 0.15 mm wide (CRAFT-05) |
| Courtyard | A horizontal or vertical line outside the courtyard moves inside it; every piece stays inside it, its half width included |
| Copper | Each line, rectangle, polygon and circle keeps only the parts whose stroke stands 0.15 mm from: the footprint's own pads; the other footprints' pads with copper on that side; the via lands on that side's outer copper, grown so that the stroke also stands 0.30 mm from the via's hole (CRAFT-07, the DRC form of its rule row) |
| Pieces | A piece shorter than 0.15 mm is dropped |
| Pin 1 | When clipping would leave no pin-1 or polarity mark where the part had one (CRAFT-13's test, the craft checks' `pin1.next_to_pin1`), the marks are kept whole |

Filled silk shapes and arcs are only kept (arcs are widened); board-level silk (texts and graphics outside footprints) is left to whoever places it. Pads are taken as axis-aligned boxes around their copper (larger than a rounded or turned pad) and vias as circles, so a kept piece never comes closer than the clearance. The board's footprints then differ from their library copies in their silk only. The result is stable: a second run changes nothing.

`lands.normalise(text, extra=…, turn=…)` applies the same policy to one land (a `.kicad_mod`, or a footprint form of a board with its angle), for a generator that writes its own library copies of stock lands.
