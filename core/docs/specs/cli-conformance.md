# Command-line conformance

- **Status:** draft
- **Tool:** `odw cli` (`bin/odw-cli`, `core/odw/cli_inventory.py`, `core/odw/cli_probe.py`, `core/odw/cli_rules.py`, `core/odw/cli_conformance.py`); shared helpers `core/odw/clikit.py` and `lib/cli.sh`
- **Implements:** the [command standard](command-standard.md) §5 (every command-line surface) and §8 (conformance test), item 9 and, for plugins, items 1 to 6
- **Schemas:** `opendap.cli-inventory/v1` (`schemas/cli-inventory.schema.json`), `opendap.check-result/v1`, `opendap.matrix/v1`
- **Requirements:** TK-009, TK-010, TK-011

`odw cli list` inventories every command-line surface of the public roots; `odw cli check` grades each one against its row of the command standard's §5 table and writes the result as an evaluation matrix.

## Inventory

Roots are the `[[repository]]` paths of the workspace manifest (`manifest.toml`, [workspace manifest](../../../workspace/docs/specs/workspace-manifest.md); a `repos.tsv` where there is none); `--root` limits the run to some of them. An executable is:

- a tracked file in a `bin/`, `scripts/`, `tools/` or `hooks/` folder, or anywhere below a folder that declares tools in its own `tools.toml` (the tools root's domain folders: an engine there sits in a subfolder such as `pcb/craft/`; HL-71), at any depth, that has mode 755, a shebang or a Python `__main__` block; below a folder that declares tools, the modules of the `odw` package and an engine's `__main__.py` are not executables, since their plugin runs them; tests (`test_*`, `tests/`), fixtures, `vendor/` trees, `__init__.py` and library modules are not executables;
- a binary target of a Cargo package: each `[[bin]]`, else `src/main.rs`, and every `src/bin/*.rs`.

| Kind | Which executables | §5 row |
| --- | --- | --- |
| `umbrella` | `odw`, `opendap` | `opendap` and `odw` plugins |
| `plugin` | `odw-*`, `opendap-*` | `opendap` and `odw` plugins |
| `device-binary` | Cargo binaries of a crate `opendap deploy` installs (`[package.metadata.opendap.deploy]`) and of a HAT's `software/`; files an image installs (`mkosi.extra/`) | device binaries |
| `host-binary` | every other Cargo binary, and other files in a `bin/` folder | device binaries |
| `script` | everything else | repository scripts, generators, studies |
| `hook` | files under `hooks/`, files a `.pre-commit-hooks.yaml` or a plugin's `hooks.json` runs, and image build scripts (`*.chroot`) | hooks |

Each entry carries the facts read from its source and from the sources it runs, two levels down (`python -m`, a script it `exec`s, a shell library it sources, a module it imports, including each module a `from pkg import a, b` names): the flags it names (`--help`, `--json`, `--dry-run`, `--check`), whether it prompts (Python's `input()`, not a method of that name), whether it writes files or changes state, whether it uses the network, a VM or a disk image, exit statuses other than 0, 1 and 2, subcommands outside the closed verb set, and the argument parser (`argparse`, `clap`) that guarantees `--help` and exit 2 on an unknown flag. A Cargo binary's sources are its crate's and those of the crates it depends on in the same repository, so a `--help` handled in `cli.rs` counts.

## Probes

An executable is run only when its source handles `--help` and it is not a device binary, a hook, a Cargo binary (not built by the test; a Cargo umbrella, `odw`, runs as its checkout's release build, `target/release/<name>` in its crate folder or a folder above it up to the repository, when there is one), or a command that uses the network, a VM, a disk image or a system service; the inventory says why each other executable was read from source only. A command that uses the network, a VM, a disk image or a system service and handles `--help` is run for `--help` and the unknown flag only, and only inside the macOS sandbox, never for its `--json` calls (`probe_scope = "sandboxed-help"`); where there is no sandbox it is not run. Each run:

- has stdin at end of file and no terminal, `NO_COLOR=1`, an empty temporary working folder and a timeout (`--timeout`, 20 s by default);
- on macOS runs inside a sandbox that denies the network and every file write outside that folder, the uv cache and Python virtual environments.

The probes are `--help`, an unknown flag (`--odw-no-such-flag`) and, for a tool whose `tools.toml` entry declares a `probe` (a read-only call, or a list of calls each run and each required to pass, a call being a table `{ call, reaches }` when it names the script it runs, which that call's result then verifies (`json_reaches`), `{root}` for the folder of that `tools.toml` and `{workspace}` for the workspace; inventoried as `json_probe`, a list of calls, with `declared_in`), those calls; an umbrella's is `help --json`. A tool with no public input to read from is probed on a fixture under `tests/fixtures/` (`odw plan list` on `tests/fixtures/programme`, `odw verify coverage` on `tests/fixtures/verification`; the hardware tools on that folder's own `tests/fixtures/`); `odw rename`, which has no public rename map, is probed on a refused call and its `opendap.error/v1` document. A script a tool runs has no `probe` of its own: the tool's call that runs it names it (`reaches`), and the script is verified through that call (`sch-craft-check.py` through `craft check --json` on a symbol library, `craftrules.py` through `craft rules render --check --json`). An executable that declares `--json` and that no call names is unverified (`pcb-craft-check.py`, which needs KiCad). `--jobs` (4 by default) runs that many executables at a time.

`odw cli` passes its own test in the merged `tools` root, on the checkout itself and on a copy of its `core/` and `schemas/` folders with the root's Python project (`core/tests/test_cli_conformance.py`).

## Rules

| Criterion | Rule | Applies to |
| --- | --- | --- |
| `help` | `--help` exits 0 with usage on stdout | all but hooks |
| `help-first-line` | the first line is `<front> <tool>: <summary>`, with the `tools.toml` summary when declared (§6) | plugins |
| `unknown-flag` | an unknown flag exits 2 | all but hooks |
| `json` | `--json` is offered, and the probe's output is one JSON document (or NDJSON ending in one) with a `schema`; a plugin without machine output says so in `--help` | all but hooks; a warning for non-plugins |
| `no-prompt` | no prompt in source; every probe returns with stdin at end of file and no terminal | all |
| `exit-status` | no exit status other than 0, 1, 2 in source or in a probe (`opendap*` may also use 3 to 11 and 130) | all |
| `error-code` | errors carry a stable dotted code and a hint | umbrellas, plugins, device and host binaries |
| `dry-run` | a command that changes state takes `--dry-run` | umbrellas, plugins, device and host binaries |
| `generator-check` | a script that writes files takes `--check`; an installer is one (`--check` says what it would install or change, and installs nothing) | scripts |
| `verbs` | no subcommand named `info`, `show`, `ls`, `rm` or `remove` | umbrellas, plugins, device and host binaries |
| `tools-toml` | declared in its root's `tools.toml`, or in that of a folder directly below the root (the merged `tools` root) | plugins |
| `hook-message` | reports on stderr | hooks |

A cell says whether it comes from a probe or from source. A rule read from source with no parser that guarantees it is `unverified`. The verdict per executable follows the matrix's `worst-state` rule: `fail` when any cell fails, `incomplete` when one is a warning or unverified, `pass` otherwise.

## Shared helper

Every tool of this repository gets the plugin contract (command standard §6) from one place instead of writing it by hand:

| Helper | For | Gives |
| --- | --- | --- |
| `odw.clikit` (`core/odw/clikit.py`) | Python tools | `CliError(code, message, hint, fix, status, details)`; `report()` (text on stderr, `opendap.error/v1` on stdout with `--json`, `details` added to its `error`); `load_toml(path, code, shown, fix, status)`, a TOML file that does not parse as `CliError(code)` with its file, line and column, never a traceback; `Parser`, an argparse whose `--help` starts `<front> <tool>: <summary>` and ends with examples, and whose usage errors are `input.invalid` with exit 2; `summary(name, tools_toml)` from a root's `tools.toml` (this one by default); the module loads on Python 3.9, KiCad's, while `summary` needs 3.11; `main()`, which maps `--help`, errors and results to exit status 0, 1, 2; `workspace_root(start)`, the workspace lookup (read-only; `odw.workspace.root` is this function, so a tool that only reads the workspace imports no writes) |
| `lib/cli.sh` (`core/lib/cli.sh`) | POSIX shell tools | `cli_fail CODE MSG HINT FIX [STATUS]`, `cli_usage`, `cli_json_str`, `cli_help` (first line from `tools.toml`), `cli_summary`, and `cli_interactive`, true only with a terminal on stdin and stdout and neither `CI` nor `ODAP_NONINTERACTIVE` set |

The error text is `<front> <tool>: error <code>: <message>`, then an indented `hint: <hint>` line and an indented `fix: <command>` line. Codes are dotted, lower case, and stable once published (`input.invalid`, `workspace.not_found`, `tool.not_found`, `task.claimed`, …). A tool in another folder of the `tools` root finds the helpers as `core/` of the same repository, else as `$ODAP_TOOLS_DIR/core` (`odw` exports `ODAP_TOOLS_DIR` for the tools it runs), else as `core/` of the `tools` row of the workspace manifest, as for any other repository.

## Output

- `odw cli list [--json]`: the inventory (`opendap.cli-inventory/v1`: `items`, `counts` by kind).
- `odw cli check [--json]`: one `opendap.check-result/v1` result per cell that applies (`<path>#<criterion>`); without `--json`, a summary per root and the executables that fail each rule.
- `--write DIR`: `DIR/cli-conformance.json` (`opendap.matrix/v1`, options = executables grouped by root, criteria = the rules above) and `DIR/cli-conformance.md` (the matrix, its reasons and a table by root), both marked generated; `--dry-run` names them and writes nothing.
- Exit status: 0 every executable passes or is incomplete (or `list` succeeded), 1 one fails, 2 usage error. Errors carry a dotted code, a hint and a fix on stderr, and with `--json` an `opendap.error/v1` document on stdout.
