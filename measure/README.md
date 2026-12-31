# Toolkit measure

Measurement tooling for OpenDAP: what a session shows or plays, recorded and measured against the design and the requirements. It runs on the virtual T1 now and on prototypes later; dedicated lab instruments are not assumed (TK-012).

## Layout

- `bin/odw-motion` — `odw motion` (a thin entry point; the engine is `motion/cli.py`): records motion (a QEMU machine's own display over QMP, or a region of the host's screen), measures it (segments, visible duration against the design system's motion tokens, read live from Blackbird's export `ui/export/css/tokens.css` (found through `ODAP_BLACKBIRD_DIR` or the workspace's `blackbird` row) or `--tokens FILE`, and refused with that fix when neither is there; the report names the file and its values; effective frame rate, held frames, a tracked element's curve) and extracts only the frames worth looking at, cropped, in one contact sheet. Needs ffmpeg (`env/Brewfile`). `record` and `frames` take `--dry-run`; `analyze --json` prints `opendap.motion-analysis/v1`; errors carry a dotted code, a hint and a fix from the [shared helpers](../core/docs/specs/cli-conformance.md#shared-helper), found as `core/` of the same repository when this checkout is one of its folders (the merged `tools` root), else `$ODAP_TOOLS_DIR/core` (`odw` exports `ODAP_TOOLS_DIR`), else `core/` of the `tools` row of the workspace manifest, or of `repos.tsv` where there is none (`tests/test_host_lookup.py` builds each case)
- `motion/` — the engine of `odw motion`: its command line (`cli.py`), recording (`record.py`: the host's screen, or a QEMU display over QMP), analysis (`analyze.py`), contact sheets (`frames.py`, over `analyze.py`), the design-system tokens (`tokens.py`) and its entry point (`__main__.py`); `tests/test_modules.py` checks which imports which
- `tools.toml` — the tools this folder declares to the maintainers' umbrella command
- `tests/cli.sh` — `odw motion`'s command-line contract (`--help`, an unknown flag, error codes, `--dry-run`), without a screen or a recording; run by pre-commit
- `tests/fixtures/tokens.css` — a tokens file shaped like Blackbird's export, with other durations
- `tests/test_motion.py` — the engine's argument parsers and, on a synthetic recording made with ffmpeg, its analysis (segment, visible duration, nearest token from a fixture `tokens.css`, tracked curve), the token file's lookup and refusals, and the contact sheet: `python3 -m unittest discover tests`; run by pre-commit
- `tests/test_host_lookup.py` — where the engine finds toolkit-host's helpers, in both toolkit layouts

## License

This folder follows the [REUSE](https://reuse.software) layout: license texts live in the root's `LICENSES/` and the root's `REUSE.toml` maps each path to its license.

- Default: **GNU GPL v3.0 or later** (`GPL-3.0-or-later`)
- Markdown files and `docs/`: **Creative Commons Attribution-ShareAlike 4.0** (`CC-BY-SA-4.0`)

Copyright © 2026 The OpenDAP Project.
