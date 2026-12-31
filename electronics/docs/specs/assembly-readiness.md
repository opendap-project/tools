# Assembly readiness (`odw pcb readiness`)

- **Status:** Draft 1 (2026-12-31)
- **Engine:** [`pcb/readiness/`](../../pcb/readiness): `readiness.py` (command line, matrix, outputs), `checks.py` (the checks), `kicadfp.py` (board, footprint library table and footprint geometry), `libsidx.py` (the libs index), `package.py` (the fab package against the board); tests in `pcb/readiness/tests/`.
- **Output:** an evaluation matrix, `opendap.matrix/v1` (core `odw.evaluate`, [spec](../../../core/docs/specs/evaluation-matrix.md)): one option per BOM line, one criterion per check, a state and a reason in every cell.

## 1. What it answers

Is every line of a board's BOM ready for turn-key assembly? For each line: can it be ordered (Manufacturer and MPN), does the part record give its lifecycle and its datasheet, does its land come from a cited drawing, does it have a 3D model, and does its footprint follow the pick-and-place (CPL) convention? With `--package`, are the BOM and the pick-and-place file that `odw pcb fab` wrote the same as the board?

It reads files only and needs no KiCad: the board (`.kicad_pcb`), its `fp-lib-table`, the libs checkout the component pins, and the optional inputs below. Sourcing facts are not checked here; `odw parts matrix` evaluates them into a private folder.

## 2. Usage

```sh
odw pcb readiness BOARD.kicad_pcb [--libs DIR] [--lines FILE] [--lands FILE] [--package DIR] [--cache] [--out DIR] [--json]
```

- `--libs`: the libs checkout; default `$ODAP_LIBS_DIR`, which `odw pcb` sets from the component's `component.toml` (`pcb/consumes.py`).
- `--lines`: a TOML file whose `[[line]]` tables carry `line` and `mpns`; each matrix row of a listed MPN is labelled `L<line>` and the rows follow the line order. Any file of that shape serves (a board's BOM line data).
- `--lands`: the board's land checks (§4), for footprints libs does not generate.
- `--package`: a fab package folder (`<name>-pos.csv`, `<name>-bom.csv`).
- `--cache`: also verify each recorded datasheet in the local parts cache (`odw parts sync`), by sha256. Machine-dependent, so off by default.
- `--out`: writes `<board>-readiness.md` (summary, matrix and reasons), `.csv` (one row per line and check: line, mpn, footprint, refs, check, result, reason) and `.json` (the matrix). Without `--out` or `--json` the Markdown goes to stdout.

Exit status: 0 when no line fails, 1 when a line fails or the package holds references the board does not place or list, 2 usage or input error.

## 3. Lines

A line is what the fab BOM groups: the board's footprints that are in the BOM (not `exclude_from_bom`, `dnp` or `board_only`), grouped by Value, Footprint and MPN, the grouping `odw pcb fab` passes to `kicad-cli sch export bom`. The verdict of a line follows the `worst-state` rule: fail if a check fails, incomplete if a check is a warning or unverified, pass otherwise.

## 4. Checks

| Check | pass | warning | fail | unverified |
|---|---|---|---|---|
| `mpn` | every part has Manufacturer and MPN, one manufacturer | — | a part without either, or one MPN with several manufacturers | — |
| `lifecycle` | the libs part data (`kicad/generator/parts/`, `bga/`) or part record (`records/`) whose `mpn`, or one of whose `orderable` codes, equals the line's MPN exactly gives an active status (Active, Production); with no such record, a series record (`kicad/generator/series/`) of the line's manufacturer whose code prefix starts the MPN (the longest wins) gives it for the series, and the row names the series and the prefix | a generic resistor or capacitor (footprint `R_*`, `C_*`) that no series claims: libs keeps no part record for parts chosen by value (PLIB-003) | no record; or the status says NRND, EOL, obsolete, last time buy or discontinued | the maker states no status (`Not stated`, `Not read`), or the word is not recognised |
| `datasheet` | a `datasheet` file of the MPN in `parts/manifest.toml`, or else the file its series record names by id, with a sha256 (and, with `--cache`, cached with that sha256) | no sha256; only a URL in the footprint's Datasheet field; not in the cache | no datasheet at all | — |
| `land` | libs generator data with a citation (`land_pattern` manufacturer or drawing, BGA data, land, tail), or a land check `status = "verified"` | `land_pattern = "ipc7351b"`: derived from the package drawing, the maker publishes no land; a land check `status = "deviates"`: compared, and outside the maker's land (the reason gives the numbers) | a libs footprint with no generator data | a value of the land data marked **UNVERIFIED** (the reason names where), a land check `status = "unverified"`, or no source at all |
| `model` | every part has a 3D model whose file exists | — | no model, or a file that is not there | a path variable is not set |
| `cpl` | the anchor is the body centre and pin 1 is in the zero orientation | the anchor is off the body centre, or the footprint needs a turn to reach the zero orientation | — | pin 1 is at the body centre, or the footprint is not found |
| `pos` (`--package`) | every part of the line that is in the pick-and-place is there with the board's position, rotation and side | — | missing or different | — |
| `bom` (`--package`) | the line is one BOM row with exactly its references and its MPN | — | a reference missing, the line split or merged, another MPN | — |

### CPL convention

`kicad-cli pcb export pos` (KiCad 10, CSV, mm, no `--use-drill-file-origin`) writes each footprint's anchor as PosX = x and PosY = −y of the board file, the rotation as the board file stores it, on both sides, and the side as `top` or `bottom` (read from KiCad 10.0.7's output on the T1 main board, 2026-12-31). The assembler places the part's centre on that point and turns it from its own zero orientation, so:

- **Origin:** the body centre is the box of the footprint's F.Fab outline (else its courtyard, else its pads); an anchor more than 0.01 mm from it (the board file's rounding) is reported with the distance, since the assembler then has to offset the part.
- **Zero orientation:** pin 1 (pad `1` or `A1`) at the top left, or at the top for a pin 1 in the middle of a side, as the KiCad Library Conventions state after IPC-7351 ([KLC F4.2](https://klc.kicad.org/footprint/f4/f4.2.html)); for a two-terminal part, pad 1 at the left, as KiCad's stock chip footprints draw it (`R_0402_1005Metric`; IPC-7351's own text not read: **UNVERIFIED**). A footprint drawn otherwise is reported with the counter-clockwise turn (90, 180 or 270°, seen from the top) that brings it there: the rotation correction the assembler applies.

The rotation of bottom-side parts follows KiCad's convention (seen from the top); each assembler states its own, a question for its DFM review.

### Land checks file (`opendap.land-checks/v1`)

For a footprint libs does not generate (a KiCad stock land, a project land), the board records what its land was checked against:

```toml
schema = "opendap.land-checks/v1"

[[land]]
footprint = "Lib:Name"          # or the bare footprint name
mpns = ["GRM15*"]               # optional: only these parts (shell patterns); empty or absent = every part on it
status = "verified"             # verified (within the maker's land) | deviates (compared, outside it) | unverified
source = "Murata GRM155 data sheet, p. 18, Figure 'Land pattern'"   # document, revision, page, figure
reason = "..."                  # required when deviates (the numbers) or unverified (what was not read or not given)
```

## 5. Sources

- Evaluation matrix: tools core `odw.evaluate`, `docs/specs/evaluation-matrix.md`.
- Part record and part data: libs `parts/manifest.toml` (tools `parts/docs/specs/part-record.md`), libs `kicad/generator/README.md` (lifecycle and second sources, PLIB-003; series records: `[series]` with `name`, `manufacturer`, `codes` (ordering-code prefixes, four characters or more, each ending in one `*`; two series of one maker never overlap), `datasheet` (a manifest file id), optional `lifecycle` and `notes`, checked by `odw library kigen --check`).
- Fab package: `odw pcb fab` (`pcb/fab.py`): `--group-by Value,Footprint,MPN`, `--exclude-dnp`.
- KiCad Library Conventions F4.2, footprint pin 1 placement: <https://klc.kicad.org/footprint/f4/f4.2.html>.
