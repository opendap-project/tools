# Toolkit core

What every domain of the tools root shares: the command-line conventions and their conformance test, the evaluation-matrix engine, and the `odw` package's shared modules.

## Layout

- `odw/` — the shared modules of the `odw` package, which every domain folder's `odw/` joins (`__init__.py`): `clikit` (the command-line behaviour every tool shares: `--help` from `tools.toml`, errors with a code, a hint and a fix, exit status 0, 1, 2), `schemas` (the validator of the root's [`schemas/`](../schemas/README.md)), `fetch` (the one hash-verified fetch cache, `~/.cache/opendap/<kind>/`: a download is installed only when it verifies, a cached file is verified before reuse; `python3 core/odw/fetch.py` for shell callers such as `odw qemu` and `odw vmnet`; part data, vendor models and pinned releases go through it), `workspace` (the one workspace lookup: the workspace this user owns, its repository lists and rows, a repository's checkout, public, or from a private overlay list this user owns for a repository the public list does not name, and a consumed repository at its pinned tag), `evaluate` (the [evaluation matrix](docs/specs/evaluation-matrix.md) engine), and `cli_inventory`, `cli_probe`, `cli_rules`, `cli_conformance` (the [command-line conformance](docs/specs/cli-conformance.md) test)
- `lib/cli.sh` — the same behaviour for POSIX shell tools, sourced by every folder's shell plugins
- `clihost.py` — how the Python engines of every domain load `odw.clikit` (core/ on their path, then `clihost.load()`), on KiCad's Python 3.9 too
- `kicad/sexpr.py` — the one KiCad S-expression model the craft checks read; `kicad/sexpr_write.py` writes S-expressions as KiCad does (`q`, `n`); `kicad/sexpr_span.py` finds a list's span and its children in a file's text, for tools that edit a file in place and keep every other byte (`odw variant`'s writers, the schematic generator)
- `render/`, `bin/odw-render` — `odw render list|update|check` ([spec](docs/specs/render-tool.md); RFC 0021): a component's committed visual outputs, generated and checked by their source-hash stamps; the dispatcher, the output manifest, the stamps and the normalisation are here, the KiCad adapter in `electronics/render/` and the CAD adapters in `mechanical/render/`; tests in `render/tests/`
- `component/`, `bin/odw-component` — `odw component validate`: a component's `export/component.yaml` against the [component export contract](docs/specs/component-export.md) and [`schemas/component.schema.json`](../schemas/component.schema.json); `odw component export`: the path of a consumed component's export at the tag its consumer pins; it runs in the root's uv project with its `engines` group
- `bin/odw-interface`, `odw/interfaces.py`, `hooks/interface-records.sh` — `odw interface check`: interface records (`opendap.interface/v1`, RFC 0018), their profiles and their data ([spec](docs/specs/interface-records.md)); the shared hook `interface-records` runs it in the root's uv project
- `bin/odw-cli` — `odw cli`: every command-line surface of the public roots, inventoried and checked against the [command standard](docs/specs/command-standard.md) (`list`, `check`); writes the conformance matrix
- `tools.toml` — the tools this folder declares to the maintainers' umbrella command
- `tests/` — the tests of these modules, run by `uv run pytest` from the tools root; `tests/git-leak.sh DIR COMMAND…` proves a suite never writes into the repository a hook commits (HL-64); `tests/clifixtures.py` holds the fixture helpers other domains' tests share
- `docs/specs/` — the command standard, command-line conformance, the evaluation matrix, the render tool and interface records

## License

This folder follows the [REUSE](https://reuse.software) layout: license texts live in the root's `LICENSES/` and the root's `REUSE.toml` maps each path to its license.

- Default: **GNU GPL v3.0 or later** (`GPL-3.0-or-later`)
- Markdown files and `docs/`: **Creative Commons Attribution-ShareAlike 4.0** (`CC-BY-SA-4.0`)

Copyright © 2026 The OpenDAP Project.
