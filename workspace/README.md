# Toolkit workspace

The maintainers' workspace tools: `odw` itself (dispatch, discovery, `check`, `doctor`), the programme plan, the audit, the shared files and the cut engine of the restructure.

## Layout

- `dispatch/` — `odw`, the maintainers' umbrella command ([command standard](../core/docs/specs/command-standard.md) §1–§4): `odw <tool>` runs the tool a workspace root's `tools.toml` declares (then `odw-<tool>` on `PATH`); `odw help [--json] [--all]` lists them with summary, audience and stability; `odw check [--stage fast|full|release] [PATHS…]` runs a root's `check.toml` stage on the changed paths and reports `opendap.check-result/v1`; `odw doctor [--json]` reports duplicate names, unsafe or invalid `tools.toml` entries, summaries over 100 characters and tools whose `--help` fails. The dispatch is a library the `opendap` CLI can reuse. `setup.sh` builds it and links it into `~/.local/bin`
- `bin/odw-init`, `bin/odw-update`, `bin/odw-status` — the workspace's clones from its manifest (`manifest.toml`): `init` clones what is missing, `update` fast-forwards the clean clones and reports the dirty ones without touching them, `status` reports each clone's branch, ahead/behind and dirty state; Python 3.9 and the standard library only, so the workspace's `scripts/bootstrap.sh` runs `init` on a fresh machine: [workspace manifest](docs/specs/workspace-manifest.md)
- `bin/odw-manifest` — `odw manifest check` validates the workspace manifest and the private overlay's, and the `repos.tsv` each generates for one release; `odw manifest render` writes those: [workspace manifest](docs/specs/workspace-manifest.md)
- `bin/odw-plan` — a maintainers' programme as data (tasks, decisions, claims, generated index, and `mirror`: its public tasks as one tracking issue per accepted RFC): [programme plan](docs/specs/programme-plan.md)
- `bin/odw-crates` — `odw crates check`: a Rust crate's folder is its name below its Cargo workspace's crate prefix: [crate folders](docs/specs/crates.md)
- `bin/odw-license` — `odw license check`: REUSE lint plus every `REUSE.toml` annotation against the licensing policy as data (the workspace's `templates/licensing.toml`); `odw license policy` prints it: [licensing check](docs/specs/license.md)
- `bin/odw-audit` — workspace metrics from every repository's tracked files, with dated snapshots: [workspace audit](docs/specs/workspace-audit.md)
- `bin/odw-sync` — shared boilerplate from the workspace templates: `--check` reports drift, `--apply` repairs it; it also generates each repository's `.github/CODEOWNERS` from the workspace's `owners.tsv`: [workspace sync](docs/specs/workspace-sync.md)
- `bin/odw-rename` — one root's cut from the rename map ([RFC 0017](https://github.com/opendap-project/rfcs/blob/main/text/0017-naming-and-topology.md) §7): `merge` builds the root repository from its sources with their history, `plan` lists every move and link, URL and identifier rewrite, `apply` performs them with `git mv` and local commits, `check` lists the old names left, `links` the old and broken repository URLs left across the workspace after the cuts: [rename](docs/specs/rename.md)
- `hooks/` — the shared pre-commit hooks' scripts that check a whole repository (stray files, fab outputs, visual outputs); every hook, its entry and how to pin them: [shared hooks](hooks/README.md)
- `odw/` — their modules of the `odw` package (`audit`, `crates`, `license`, `plan`, `plan_mirror`, `sync`, `owners`, `check_hooks`, and `rename*`, the cut engine)
- `Cargo.toml`, `Cargo.lock` — the Cargo workspace of `dispatch/`, with the crate prefix `odw` (a crate's folder is its name, [RFC 0022](https://github.com/opendap-project/rfcs/blob/main/text/0022-crate-folders-are-crate-names.md)); `odw crates check` (`odw/crates.py`, [spec](docs/specs/crates.md)) and the shared `crate-folders` hook hold every repository's crates to it
- `rust-toolchain.toml` — the Rust toolchain `odw` builds with; `setup.sh` builds it from this folder into `target/`
- `tools.toml` — the tools this folder declares to the maintainers' umbrella command
- `tests/` — their tests, run by `uv run pytest` from the tools root; the crate's tests run with `cargo test` from this folder
- `docs/specs/` — the programme plan, the workspace audit, workspace sync and the rename (cut) engine; and the [verification spec](docs/specs/verification.md) (levels, the bit-perfect method, traceability), from `verify/`

## License

This folder follows the [REUSE](https://reuse.software) layout: license texts live in the root's `LICENSES/` and the root's `REUSE.toml` maps each path to its license.

- Default: **GNU GPL v3.0 or later** (`GPL-3.0-or-later`)
- Markdown files and `docs/`: **Creative Commons Attribution-ShareAlike 4.0** (`CC-BY-SA-4.0`)
- `dispatch/`: **Mozilla Public License 2.0** (`MPL-2.0`), a library the `opendap` CLI builds on

Copyright © 2026 The OpenDAP Project.
