# Composed KiCad rule files

A KiCad project reads one `<project>.kicad_dru`. OpenDAP composes it from a fab rule set (libs' `kicad/design-rules/`, at the release the component pins, reached as `${ODAP_LIBS_DIR}`) and the board's product rules. The sources are listed, in order, in a manifest next to the project:

```toml
# hardware/t1-board.dru.toml
version = 1
sources = [
  "${ODAP_LIBS_DIR}/kicad/design-rules/pcbway-hdi/pcbway-hdi.kicad_dru",
  "hardware/rules/t1-board.kicad_dru",
]
```

Paths are relative to the component's folder: the repository root, or, in a root that merged several components (the `t1` root's `board/`), the nearest folder above the manifest from which every source resolves. A source that starts with `${ODAP_LIBS_DIR}/` is read from the libs release the component pins (`component.toml`, `[consumes] libs = "vX.Y.Z"`, D-LIBS-PIN): the workspace's one libs checkout (`ODAP_LIBS_DIR`, else the libs row of `repos.tsv`), which must be at that tag ([`../consumes.py`](../consumes.py)); the composed file names such a source by the variable, so it is the same on every machine. The composed file has `(version 1)` once, then each source's rules, each block preceded by a comment with the source path and its sha256; two rules with the same name are an error. `compose.py compose MANIFEST` writes it (`--dry-run` composes and names the file, writing nothing) and `compose.py check [--json] [MANIFEST…]` verifies it; with no manifest, `check` covers every `*.dru.toml` in the repository. Python 3.11 or later, standard library only.

The same engine is the maintainers' `odw dru compose|check` (`electronics/bin/odw-dru`, declared in `electronics/tools.toml`) and the shared `kicad-dru-composed` pre-commit hook, so the tool and the hook never disagree; one test suite covers both: from this folder, `python3 -m unittest discover tests`.
