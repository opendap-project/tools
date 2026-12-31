# Toolkit sim

The study runner of the tools root: a board's simulation regression checks, run against limits taken from its constraints and ADRs (ngspice today), and a steady-state thermal network engine for device thermal models.

## Layout

- `bin/odw-sim` — `odw sim [run|list|fetch|batch]`: runs the checks of a component's `studies/*/*/checks.toml` (and the older `sim/*/checks.toml`) ([study format](docs/specs/study-format.md)), and `batch` runs a study's sweep cases; `--dry-run` names what would run and writes nothing, `list --json` prints `opendap.sim-checks/v1`
- `__main__.py`, `cli.py`, `runner.py`, `study.py`, `ngspice.py` — the engine (`bin/odw-sim` only runs it): `study.py` discovers and validates `checks.toml` and fetches its models (vendor files from the parts cache, open models from the pinned libs release), `runner.py` runs a check and judges its value, `cli.py` parses the arguments and prints the table and the report, `ngspice.py` renders netlists and runs `batch`; `cli.py` imports `runner.py` and `study.py`, `runner.py` imports `study.py`, and `study.py` imports neither; it loads the shared command-line helpers through core's `clihost.py`, and fetches models with the parts tool's sync
- `thermal.py` — steady-state thermal networks (standard library only): nodes, links (a conductance, a slab, a thin air gap with radiation, an outer face with natural convection and radiation) and heat sources, solved for the node temperatures, and `power_for`, the largest load a network holds within a temperature limit ([thermal networks](docs/specs/thermal-network.md)); a device's thermal model builds its network from its own data and imports it
- `tools.toml` — the tools this folder declares to the maintainers' umbrella command
- `tests/` — the thermal network on hand-computed fixtures (`test_thermal.py`), the runner on an RC fixture (`test_runner.py`, needs ngspice), `batch` and the study discovery (`test_batch.py`; its runs need ngspice) and the command-line contract (`test_cli.py`): `python3 -m unittest discover tests` from this folder; run by pre-commit
- `docs/specs/study-format.md` — the format of a study and its checks

## License

This folder follows the [REUSE](https://reuse.software) layout: license texts live in the root's `LICENSES/` and the root's `REUSE.toml` maps each path to its license.

- Default: **GNU GPL v3.0 or later** (`GPL-3.0-or-later`)
- Markdown files and `docs/`: **Creative Commons Attribution-ShareAlike 4.0** (`CC-BY-SA-4.0`)

Copyright © 2026 The OpenDAP Project.
