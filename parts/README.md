# Toolkit parts

Part data for OpenDAP: the sourcing evaluation matrix, the part record (libs parts/manifest.toml) and the sync of the files it lists.

## Layout

- `bin/odw-parts` — `odw parts matrix CANDIDATES.toml` — a sourcing evaluation matrix: stock, price breaks at the chosen quantities, lifecycle status and fetch date per part and channel (Digi-Key and LCSC without keys; Mouser, Newark, Arrow and TTI through their APIs when `MOUSER_API_KEY`, `ELEMENT14_API_KEY`, `ARROW_API_KEY` with `ARROW_LOGIN`, or `TTI_API_KEY` are set, and through the FindChips aggregator otherwise), every request within the host's robots.txt (a refused channel is reported as not read), scored availability first, then lifecycle, then price, with the reason each candidate passes or fails; writes Markdown, CSV and JSON to the `--out` folder, which is required and belongs in a private location: sourcing data is not committed to public repositories ([method and file format](docs/specs/sourcing-matrix.md)). `odw parts rk-ddr-list` reads Rockchip's DDR SDRAM Support List (PDF, through poppler's `pdftotext`) into rows or candidate stubs; `odw parts channels` shows which keys this host has. Standard library only.
- `odw parts manifest check|ids|rekey` — the part record, libs `parts/manifest.toml` as `opendap.part/v1`: `check` validates it against the schema and finds ids used twice, never recomputing an id (the shared hook `part-record`); `ids` gives every entry without one its id, assigned once; `rekey` recomputes every id once, and refuses when an id it would change is cited outside libs ([part record](docs/specs/part-record.md))
- `record/` — the engine of `odw parts manifest` (`manifest.py`: the libs manufacturer keys, ids and check; `cli.py`)
- `hooks/part-record.sh` — the shared hook `part-record`: `odw parts manifest check` in the tools uv project, from the consumer's root
- `sourcing/` — the engine of `odw parts`: the channel adapters (`channels/`, one module per channel over a shared cached fetcher), the matrix and its scoring, the command line (`partscli.py`)
- `selection/rkddr.py` — the Rockchip DDR SDRAM Support List reader behind `odw parts rk-ddr-list`
- `sync.py` — `odw parts sync`: fetches the files listed in libs parts/manifest.toml into `~/.cache/opendap/parts/<manufacturer key>/<mpn>/` (the key is the entry id's first segment; a folder named after the display name, from an older cache, is renamed or merged into it on first use) through core's hash-verified fetch cache (`core/odw/fetch.py`), installing only what matches its sha256 (`--mpn` for one part; `--check` verifies the cache and downloads nothing); `odw sim fetch` uses it for models
- `tools.toml` — the tools this folder declares to the maintainers' umbrella command
- `sourcing/tests/` — the engine on synthetic fixtures, offline; `record/tests/` — the part record's ids and check, with negative controls; `tests/` — the command-line contract of `odw parts` and `odw parts sync`; all run by pre-commit
- `docs/specs/sourcing-matrix.md` — the method and the file format
- `docs/specs/part-record.md` — the part record (`opendap.part/v1`): format, ids and check

## License

This folder follows the [REUSE](https://reuse.software) layout: license texts live in the root's `LICENSES/` and the root's `REUSE.toml` maps each path to its license.

- Default: **GNU GPL v3.0 or later** (`GPL-3.0-or-later`)
- Markdown files and `docs/`: **Creative Commons Attribution-ShareAlike 4.0** (`CC-BY-SA-4.0`)

Copyright © 2026 The OpenDAP Project.
