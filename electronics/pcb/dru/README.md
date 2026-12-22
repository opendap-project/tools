# Composed KiCad rule files

A KiCad project reads one `<project>.kicad_dru`. OpenDAP composes it from a fab rule set (kicad-lib, through the `hardware/lib/opendap` submodule) and the board's product rules. The sources are listed, in order, in a manifest next to the project:

```toml
# hardware/t1-board.dru.toml
version = 1
sources = [
  "hardware/lib/opendap/design-rules/pcbway-hdi/pcbway-hdi.kicad_dru",
  "hardware/rules/t1-board.kicad_dru",
]
```

Paths are relative to the component's folder: the repository root, or, in a root that merged several components (the `t1` root's `board/`), the nearest folder above the manifest from which every source resolves. The composed file has `(version 1)` once, then each source's rules, each block preceded by a comment with the source path and its sha256; two rules with the same name are an error. `compose.py compose MANIFEST` writes it (`--dry-run` composes and names the file, writing nothing) and `compose.py check [--json] [MANIFEST…]` verifies it; with no manifest, `check` covers every `*.dru.toml` in the repository. Python 3.11 or later, standard library only.

The same engine is the maintainers' `odw dru compose|check` (`electronics/bin/odw-dru`, declared in `electronics/tools.toml`) and the shared `kicad-dru-composed` pre-commit hook, so the tool and the hook never disagree; one test suite covers both: from this folder, `python3 -m unittest discover tests`.
