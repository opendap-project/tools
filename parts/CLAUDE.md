# Toolkit parts

The sourcing matrix (`odw parts`), the part record (`odw parts manifest`, `opendap.part/v1`) and the part file sync (`odw parts sync`, `sync.py`).

## Working here

- Sourcing data (stock, prices, quotes) is never committed to a public repository: `odw parts matrix` writes only to the `--out` folder the caller names, which belongs in a private location.
- Standard library only, except `odw parts manifest`, which validates through `odw.schemas` (jsonschema); the engine loads `odw.clikit` through `core/clihost.py`.
- The part record's format changes only with `schemas/part.schema.json`, its fixtures and `docs/specs/part-record.md` in the same change.
- Tests: `python3 -m unittest discover -s sourcing/tests`, `-s record/tests` and `-s tests`, from this folder.
