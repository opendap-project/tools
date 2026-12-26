# Schematic generator

- **Status:** draft
- **Tool:** `odw sch generate` and `odw sch overlaps` ([`bin/odw-sch`](../../bin/odw-sch); the engine in [`schematic/gen/`](../../schematic/gen/), the overlap and zone checks in [`schematic/craft/overlaps.py`](../../schematic/craft/overlaps.py)); Python 3.11 or later, standard library only. `overlaps` plots the sheets with KiCad 10's `kicad-cli`.

A board's schematic is written from data by a plugin: the board's own module that draws its blocks. The engine does everything that is not the board's: sheets, symbols placed from the libraries, nets wired by name and resolved into labels, hierarchical labels and sheet pins, bus aliases, page numbers, instance paths, tables, notes, the layout of groups and sheet symbols, the project file and the library tables. The same plugin and configuration always write the same bytes: every uuid derives from the project's namespace and the item's identity, and nothing depends on the time, the hash seed or the machine.

## Commands

```sh
odw sch generate CONFIG [--check] [--json]
odw sch overlaps ROOT.kicad_sch [SVG_DIR]
```

`generate` reads `CONFIG` (a `schematic.toml`), loads the plugin it names, runs `build(proj, api)` and writes what the plugin writes. Every sheet written is then read back for its zones (CRAFT-170, -174): titled groups, tables and the notes box never meet each other, the title block or the frame, and no symbol or label sits in them or outside the frame. `--check` writes into a scratch folder instead, compares every output with the repository and writes nothing: an output that differs, is missing, or is marked for removal and still present fails. `--json` prints `opendap.sch-generate/v1`: `written` and `removed` (paths relative to `CONFIG`'s folder), `zones` (`file`, `finding`), `differs` (`file`, `why`: `differs`, `missing`, `stale`) and `ok`.

`overlaps` plots every sheet of the project (`kicad-cli sch export svg`, OpenDAP theme) unless `SVG_DIR` holds the plots, and reports text that collides with text or lines (CRAFT-175), text too close to a no-connect cross or a component outline, group outlines too close to the frame, and the zones above.

The wrapper sets `ODAP_LIBS_DIR` from the libs release the component's `component.toml` pins (D-LIBS-PIN) when it is unset, and `ODAP_TOOLS_DIR` likewise when the component pins tools (a plugin whose board scripts read tools' `core/kicad` at that release). The engine follows the same pin: when `ODAP_TOOLS_DIR` names another tools checkout than the one running, the wrapper hands the run to that checkout's `electronics/bin/odw-sch` (once: `ODAP_SCH_ENGINE` marks a run handed over, and a second hand-over is refused), so a board is generated and checked by the engine of the release it pins, whatever `odw` is on the PATH; a pinned checkout without `odw sch` (before v0.5.16) is refused. Exit status: 0 written or current, 1 a zone collision, an overlap or a check difference, 2 a usage, configuration or plugin error (`input.invalid`, `plugin.unsafe`, `plugin.api`, `plugin.failed`), with an `opendap.error/v1` document under `--json`.

## Configuration

`schematic.toml`, beside the KiCad project it writes. Paths are relative to the file.

| Key | Type | Meaning |
|---|---|---|
| `schema` | string | `opendap.schematic/v1` |
| `plugin` | string | The plugin module (`.py`) |
| `project.name` | string | The KiCad project name: instance paths, `<name>.kicad_pro` |
| `project.namespace` | UUID | The namespace every uuid of the project derives from |
| `project.date`, `project.rev`, `project.holder` | string | The title block of every sheet |
| `libraries.stock` | array | KiCad's stock symbol libraries used, in the symbol table's order |
| `libraries.local` | string | The project-local library's nickname (symbols and footprints, `../lib/`) |
| `libraries.local_symbols` | string | The local symbol library the plugin writes |
| `libraries.fp_stock` | array | KiCad's stock footprint libraries in the footprint table |
| `libraries.kicad_dir`, `libraries.stock_dir` | string | Only for a fixture outside any component: libs `kicad/` and the stock symbol folder. A board leaves them out and takes `${ODAP_LIBS_DIR}/kicad` and `$KICAD10_SYMBOL_DIR` (else KiCad.app's) |
| `options` | table | Passed to the plugin as `api.options` |

The symbol table lists every symbol library of libs `kicad/` (sorted), the local library, then the stock ones; the footprint table every footprint library of libs `kicad/`, the local one, then `fp_stock`.

## Plugin

The plugin is a module that defines `API = 1` and `build(proj, api)`. `proj` is an empty `hierarchy.Project`; `api` is what the engine offers, below. `build` calls `api.configure(...)` before its first sheet, draws its sheets, and writes every output through `api.write`.

The plugin is loaded from its file path only, never through `sys.path`, and only when:

- `CONFIG` is a regular file of this user and not a link;
- `plugin` is a relative path that resolves inside the git toplevel of `CONFIG`'s repository, with no link on the way;
- everything the import system can load from the plugin's folder is this user's, not a link and not writable by group or others: the folder, every folder below it that an import can name (packages, namespace packages, `__pycache__`), and every file in those with an importable suffix (`.py`, `.pyc`, extension modules: `importlib.machinery.all_suffixes()`), at any depth. Folders no import can spell (`hardware`, `.git`, data) are not descended.

Anything else is refused before any plugin code runs: `input.invalid` for a missing file, an absolute path or a `CONFIG` outside any repository, `plugin.unsafe` for a link, a path outside the repository, another user's file or one writable by group or others (status 2). The plugin's folder is first on `sys.path` while it loads and builds, for its sibling imports, and removed afterwards. Its modules load only from `.py` source, each opened without following a link and run from the descriptor that was checked: a file whose device, inode, size or modification time differs from what the check saw (swapped or added after it) is refused with `plugin.unsafe`, and so is a name the folder holds only as bytecode or a compiled module. Nothing is read from or written to `__pycache__`, and the folder's modules leave `sys.modules` when the run ends. A plugin that declares another `API` is refused with `plugin.api`; an exception in `build` is `plugin.failed`, with the last frames of its traceback.

### What `api` offers (API 1)

| Member | Meaning |
|---|---|
| `version` | `1` |
| `configure(rails=, catalog=, on_place=, second_sources=, layout_debug=)` | Finish the configuration with what only the board knows, and load the libraries. `rails`: the power nets drawn as power symbols. `catalog`: an object with `parts` (key to a dict with `kind`, `value`, `spec` and fields), `fields(key, block, **extra)` and `compact(key, block, top, bottom)`. `on_place(block, ref, fields, value)`: the fields a placed part keeps after the board's own swaps. `second_sources`: libs symbol name to the second source the board's BOM names. `layout_debug`: print where the layout helpers put each group |
| `write(rel, text)`, `remove(rel)` | Write an output, or mark one that must not exist (removed by a run, reported by `--check`). Every path stays inside the repository; an output is opened with `O_NOFOLLOW`, so one that is a link, even one made after the checks, is refused |
| `read(rel)` | An output as this run left it, else as the repository has it (`None` when absent) |
| `source(rel)` | The real path of an input inside the repository |
| `path(rel)` | Where this run writes `rel` (a scratch copy under `--check`) |
| `render(proj)` | Write every sheet of the project under its file name |
| `settings`, `options`, `config_dir`, `check` | The parsed `CONFIG`, its `options` table, its folder, and whether this run is a check |
| `sheet`, `hierarchy`, `drawparts`, `drawtables`, `layout`, `library`, `files`, `grid`, `sx`, `config` | The engine's modules, below |

### Sheet files and block folders

A sheet's name (`proj.sheet(name, …)`) is its path relative to `CONFIG`'s folder, with `/` between folders: a board may keep a block and its sub-sheets in a folder of their own (`io/io.kicad_sch`, `io/io-pull.kicad_sch`). The engine writes each sheet symbol's `Sheetfile` relative to the folder of the sheet that holds it, as KiCad resolves it (checked with kicad-cli 10: a grandchild's parts are in the netlist only when its parent names it from its own folder), so the root names `io/io.kicad_sch` and `io.kicad_sch` names `io-pull.kicad_sch`. Every uuid of a sheet derives from its file's name, not its folder, so moving a block into a folder changes only where its files are and the `Sheetfile` that points at them; two sheets of one project with the same file name are refused. KiCad prints `File: <Sheetfile>` under a sheet symbol from its left edge, so a folder lengthens it: `layout_rows` starts a column's box after the previous column's file name on the same stack level, and `layout_column` spaces its columns by the file names too (1.1 mm a character, `grid.FILE_CHAR`; 1.03 to 1.05 mm measured on plots). The project's readers follow the same tree (`core/kicad/sheettree.py`, which refuses a sheet reached through a link, the file or a folder on its way: each reader stops with `input.unsafe`, status 2): the craft check, `odw sch overlaps`, `odw render` and `odw variant`.

### Engine modules

| Module | What it does |
|---|---|
| `config` | `Config` and `Libraries`: the run's settings; `get()` and `rails()` |
| `grid` | The 1.27 mm grid (`snap`, `snap_up`, `snap_down`), text width per character, pin and label directions |
| `sheet` | `Sheet`: symbols (`place`, `power`), wires, buses, junctions, no-connects, text, text boxes, group outlines, tables, `child()`; `uid()` |
| `wiring` | How a sheet wires placed pins to nets (`connect`, `connect_all`, collected rails and grounds, PWR_FLAGs) |
| `hierarchy` | `Project`: the sheet tree, net resolution (`resolve`), bus aliases (`apply_aliases`), sheet symbols (`layout_children`), page numbers, instance paths and each sheet's text (`render`) |
| `files` | The `.kicad_pro` (`project_file`, with ERC severities, net classes from a net-class file, bus aliases, text variables and board rule severities), the symbol and footprint tables |
| `library` | Symbols from libs `kicad/`, the stock and the local library: their text and pin geometry |
| `drawparts` | IC units wired to nets (`ic`, `put_unit`, `flow_units`), catalog parts (`two_pin_h`, `two_pin_v`, `vpart`, `hpart`, `part`), decoupling groups, dividers, side collectors, deferred PWR_FLAGs |
| `drawtables` | Rail and interface tables, the Notes box above the title block, the frame and title block geometry |
| `layout` | Rows of passives (`prow`), titled groups (`Group`), the left-to-right flow of groups (`Flow`), sheet symbols in reading order on a parent (`layout_rows`, `layout_column`, `check_reading`, `draw_root`) |
| `sx` | The S-expression reader (core/kicad/sexpr.py) and writer (core/kicad/sexpr_write.py: `q`, `n`), and `balanced` from core/kicad/sexpr_span.py, loaded from their files |

## Tests

`schematic/gen/tests` runs the engine on a fixture board (`tests/fixtures/board`: a plugin with three blocks, one nested and kept with its sub-sheet in a folder of their own, `io/`, a bus alias, catalog parts, a local symbol, a second source and a board swap, and its committed outputs) with `--check`, compares it with the same board drawn flat (only the root's `Sheetfile` differs), reads it with kicad-cli when installed, and covers each refusal above in scratch repositories. `core/kicad/tests` checks the writer's round trip, `parse(write(x)) == x`, on a generated sheet. `schematic/craft/tests/test_overlaps.py` checks the zones on a generated sheet.
