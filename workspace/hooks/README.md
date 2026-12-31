# Shared pre-commit hooks

Shared [pre-commit](https://pre-commit.com) hooks for every OpenDAP repository. Everything runs locally; there is no CI. The hook definitions are in `.pre-commit-hooks.yaml` at the root of this repository; each entry is a script of this checkout, in this folder or next to its engine in a domain folder.

## Hooks

| ID | What it checks | Entry |
|---|---|---|
| `kicad-erc` | ERC on changed KiCad schematics (errors only) | [`electronics/hooks/kicad-check.py`](../../electronics/hooks/kicad-check.py) `erc` |
| `kicad-drc` | DRC, with schematic parity, on changed KiCad boards (errors only) | [`electronics/hooks/kicad-check.py`](../../electronics/hooks/kicad-check.py) `drc` |
| `kicad-python-compat` | The Python KiCad's bundled interpreter runs (files that import `pcbnew` and the modules they import) stays within that interpreter's version | [`electronics/hooks/kicad-python-compat.py`](../../electronics/hooks/kicad-python-compat.py) |
| `no-fab-outputs` | No generated fab outputs (Gerbers, drill files, packages) are committed | [`no-fab-outputs.sh`](no-fab-outputs.sh) |
| `no-stray-files` | No PDFs but a component's own generated ones (stamped in a declared `outputs/`, RFC 0021), and no HTML outside `renders/web/` | [`no-stray-files.sh`](no-stray-files.sh) |
| `kicad-dru-composed` | Every `<project>.kicad_dru` with a `<project>.dru.toml` manifest equals the composition of the rule sources it lists; no duplicate rule names | [`electronics/pcb/dru/compose.py`](../../electronics/pcb/dru/compose.py) `check` |
| `dru-testboards` | Every rule set's `test/testboard.toml` is valid, names only rules of its rules file and gives every rule a row, and its committed `expected.json` is what the rows give; runs on changes to `kicad/design-rules/` rules files, data and `expected.json`, and never runs KiCad (HL-20) | [`electronics/pcb/dru/boards.py`](../../electronics/pcb/dru/boards.py) `board --check` |
| `outputs-current` | Every component's committed visual outputs match their source-hash stamp (pre-commit; hashes only) | [`outputs-current.sh`](outputs-current.sh) |
| `outputs-regenerate` | Before a push, the pushed components' outputs regenerate to the committed files | [`outputs-regenerate.sh`](outputs-regenerate.sh) |
| `crate-folders` | Every Rust crate sits at the folder its name gives below its Cargo workspace's `crate-prefix` ([RFC 0022](https://github.com/opendap-project/rfcs/blob/main/text/0022-crate-folders-are-crate-names.md), [spec](../docs/specs/crates.md)) | [`crate-folders.sh`](crate-folders.sh) |
| `docs-check` | Every Markdown file a commit changes passes `odw docs check --strict`; test fixtures and vendored trees (`vendor/`) are left out (WS-20) | [`docs-check.sh`](docs-check.sh) |
| `adr-front-matter` | Every `docs/adr` folder holding a changed ADR passes `odw docs adr`: front matter against `opendap.adr-front-matter/v1`, title numbers, no amendment section in the body, `Supersedes` and `Amends` answered in the same folder (T1-07) | [`adr-front-matter.sh`](adr-front-matter.sh) |
| `requirement-ids` | When a requirements file or `id-prefixes.tsv` changes: every prefix registered for its owner, and no file in the workspace citing an unknown requirement; skipped outside a workspace (WS-20) | [`requirement-ids.sh`](requirement-ids.sh) |
| `craft-rules-current` | The craft standard named in `args` has every rule table between its `odw craft rules` markers rendered from this release's CRAFT rules (HL-43) | [`electronics/bin/odw-craft`](../../electronics/bin/odw-craft) `rules render --check` |
| `kigen-current` | The library files `odw library kigen` writes from the data folder named in `args` equal the committed ones, the data passes the checks that need no KiCad (pin tables, part records, lands; HL-138), and the file named by an optional `--manifest` carries no product content (HL-19) | [`electronics/bin/odw-library`](../../electronics/bin/odw-library) `kigen --check` |
| `bga-current` | The library files `odw library bga` writes from the data folder named in `args` equal the committed ones (HL-19) | [`electronics/bin/odw-library`](../../electronics/bin/odw-library) `bga --check` |
| `generic-current` | The library files `odw library generic` writes from the data folder named in `args` equal the committed ones (HL-19) | [`electronics/bin/odw-library`](../../electronics/bin/odw-library) `generic --check` |
| `fpctail-current` | The library files `odw library fpctail` writes from the data folder named in `args` equal the committed ones (HL-19) | [`electronics/bin/odw-library`](../../electronics/bin/odw-library) `fpctail --check` |
| `part-record` | libs `parts/manifest.toml` is a valid `opendap.part/v1` record, no two of its external files share an id, and each id's manufacturer part is the library key from `kicad/generator`; runs in the tools uv project, which pins `jsonschema` (HL-14; [part record](../../parts/docs/specs/part-record.md)) | [`parts/hooks/part-record.sh`](../../parts/hooks/part-record.sh) |
| `interface-records` | Every interface folder (`interfaces/<id>/` holding `interface.toml`) with a changed file passes `odw interface check`: the record is `opendap.interface/v1`, each profile refines the record's base and closes itself, each data file is valid against its profile and carries the record's id and revision; runs in the tools uv project, which pins `jsonschema` (HL-47; [interface records](../../core/docs/specs/interface-records.md)) | [`core/hooks/interface-records.sh`](../../core/hooks/interface-records.sh) |

Use them from a repository's `.pre-commit-config.yaml`, pinned to a tag of this repository:

```yaml
  - repo: https://github.com/opendap-project/tools
    rev: v0.2.0
    hooks:
      - id: no-stray-files
```

Changing a hook means a new tag and updating the pins. This repository runs its own hooks from its tree with `repo: local`.

## Visual outputs

`outputs-current` and `outputs-regenerate` hold a repository to [RFC 0021](https://github.com/opendap-project/rfcs/blob/main/text/0021-committed-visual-outputs.md): each component with an `outputs.toml` commits its generated visual outputs in `outputs/`, with a source-hash stamp. Both run `odw render`'s engine from this checkout (`core/render`), so a repository needs no `odw` on its `PATH`. `outputs-current` (pre-commit, every commit) runs `check .`: it hashes the sources and outputs and fails on a stale stamp, naming `odw render update <component>`. `outputs-regenerate` (`stages: [pre-push]`) runs `check --regenerate` on the pushed files: it regenerates the components that hold them and fails when their `outputs/` then differ from the commit, naming the files to commit. It needs the programs of the declared sources (KiCad 10 for KiCad sources). Python 3.11 or later. A repository takes both from the workspace templates (the `.pre-commit-config.yaml` block, for a repository that tracks an `outputs.toml`).

## KiCad ERC and DRC

`kicad-python-compat` runs `electronics/hooks/kicad-python-compat.py FILE…` from the repository's root on the changed `.py` files. It takes the closure of the code KiCad's Python (3.9 in KiCad 10) runs: every tracked file that imports `pcbnew` and every module of the repository it imports, at any depth, a name resolving against the importing file's folder, each folder above it and each repository folder the file puts on `sys.path` (`sys.path.insert` or `append`, evaluated from `__file__`, `os.path`, `os.pardir`, `pathlib` parents and `/`, and the module-level names bound to them; a path it cannot evaluate is left out). A host script that starts KiCad's Python as a separate process is outside it. When a changed file is in the closure (or with no file, always), it refuses a 3.11-only standard module (`tomllib`) imported when a module loads outside a `try` that catches `ImportError`, an `X | Y` annotation evaluated at run time without `from __future__ import annotations`, and any file KiCad's Python cannot compile, compiled by that interpreter itself. KiCad's Python is `$KICAD_PY`, else KiCad.app's (`$KICAD_APP`); without it the compile step is skipped with a note and the source checks still run. Each finding prints as `path:line: message`. Python 3.9 or later, standard library only.

`kicad-erc` and `kicad-drc` run `electronics/hooks/kicad-check.py erc|drc FILE…` on the changed files; what differs between them, the `kicad-cli` arguments and how its report lists violations, is in the ERC engine ([`electronics/schematic/erc.py`](../../electronics/schematic/erc.py)) and the DRC engine ([`electronics/pcb/drc.py`](../../electronics/pcb/drc.py)). Only a file with a same-named `.kicad_pro` next to it is checked, with `kicad-cli` at error severity; a failing project prints `KiCad ERC failed: FILE` (or DRC) and the first 60 lines of the report. `--json` also prints an [`opendap.check-result/v1`](../../schemas/check-result.schema.json) document on stdout: one result per file (`pass`, `fail`, `skip` outside a project, `error` when `kicad-cli` gave no report) and one per violation, with its KiCad type as `rule`. `kicad-cli` is `$KICAD_CLI`, else KiCad.app's (`$KICAD_APP`, default `/Applications/KiCad/KiCad.app`), else the first on `PATH`. Python 3.9 or later, standard library only. `electronics/hooks/kicad-check.sh` is the former entry point and runs the same engine; the fab package script calls it.

## Composed KiCad rule files

`kicad-dru-composed` and `dru-testboards` run the engines of `odw dru`; the manifest format and the composition are in [its README](../../electronics/pcb/dru/README.md).

## Tests

- `workspace/tests/test_hook_manifest.py` — the manifest: ids, entries and files other repositories pin, every entry executable, this table complete
- `workspace/tests/test_no_stray_files.py` — `no-stray-files.sh` and the visual-output hooks' entry points
- `electronics/tests/test_kicad_check.py` and `electronics/pcb/dru/tests/` — the ERC/DRC and rule-composition engines
