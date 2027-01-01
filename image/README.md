# Toolkit image

Tools to build Blackbird OS images and check them, for the platform's maintainers: the `image/` domain of the maintainers' tools (`odw`, the [tools repository](../README.md)).

Each tool is an `odw-<tool>` entry point in `bin/`, run as `odw <tool>` ([command standard](../core/docs/specs/command-standard.md)); `odw help` lists them, `--help` describes each. Each does one thing, finds the repositories it works on through the workspace manifest, only one this user owns (or `ODAP_<REPOSITORY>_DIR`), and prints its result on stdout. Exit status is 0 on success, 1 on failure and 2 on a usage error (an unknown flag included). Each tool is declared in `tools.toml`, whose summary is the first line of its `--help`; errors carry a stable dotted code, a hint and a fix (a command), from the [shared helpers](../core/docs/specs/cli-conformance.md#shared-helper). Every command that changes state takes `--dry-run`, which names what it would do and changes nothing; `--json` prints one document with a `schema` (below), and errors as `opendap.error/v1`.

| Tool | Does |
|---|---|
| `odw image build [PROFILE] [--bsp PATH]` | Builds a Blackbird OS image profile (default `disk`; profiles are output formats only, blackbird os ADR 0014) with mkosi in the image build VM. It passes the profile's inputs from other repositories as blackbird's `os/image/profiles.toml` lists them (the table the developers' `opendap image build` reads too), with no case per profile: the board support package (`--bsp` replaces it), the development key (only with the profile's own support package, never with another board's) and Blackbird UI's fonts; for `disk`, the virtual board's support package and the development key. The former profile name `qemu` is refused with `image.profile_renamed` and the fix `odw image build disk`. A profile without its row in that table is refused with `image.profile_unknown` (exit 2), and a blackbird checkout without the table with `image.profiles_missing` and the fix `git -C <blackbird> pull`, instead of building it without its inputs. The key's tree is read by the layout `opendap dev-key` keeps (`~/.local/share/opendap/dev-ssh/tree`); without it the build fails with `dev_key.missing` and the fix `opendap dev-key create`. The `sysroot` profile builds the sysroot archive that `opendap sysroot install --from "$(odw image path sysroot)"` unpacks. While it builds, the output has a `.building` marker beside it (`opendap emulator status` reports it). It prints the output's path. `--dry-run` checks the profile and its inputs and names the mkosi command |
| `odw image path [PROFILE]`, `odw image vm start\|stop\|status\|shell` | Where an output is, named from the profile's own `mkosi.conf` (`Output=`, `Format=`, `CompressOutput=`); the build VM (Lima, created on first use from `env/build-vm.yaml` with this workspace mounted). It holds its CPUs and memory while it runs, so it stops itself after `ODAP_BUILD_VM_IDLE` minutes (default 10, `0`: never) with no build and no shell into it, and starts again on the next use. Its watcher sleeps until the last use would expire instead of polling at a fixed rate. `path --json`: `opendap.image-output/v1`; `vm status --json`: `opendap.build-vm/v1` |
| `odw security-check [--json] [--dry-run]` | Checks built images' package manifests against Debian's security archive and the updates and backports suites of the image's own mirror (`Mirror=` in blackbird `os/image/mkosi.conf`); `--json` prints `opendap.check-result/v1`, `--dry-run` does not record the run |
| `odw security-check --due [--record FILE] [--interval-days N] [--json]` | Says whether the next check is due from the run record (the one a run writes, `<workspace>/.state/security-check`, or `FILE`): due when the last run is `N` days old or more (default 7) or never happened; reads nothing else, downloads nothing and writes nothing; exit 1 when due, 0 when not; `--json` prints `opendap.check-result/v1` with one result `due` whose value is the age in days |

The developer commands that lived here (cross-builds, the sysroot's install, deploying development extensions, the development key, building a derivative's image) are `opendap` commands now: `opendap cross`, `opendap sysroot`, `opendap deploy`, `opendap dev-key` and `opendap image build`, in the host CLI's [command reference](https://github.com/opendap-project/host/blob/main/cli/docs/reference/commands.md). A maintainer tool may use them; they never need `odw`.

Run them as `odw <tool>` (`env/setup.sh` links `odw` into `~/.local/bin` and installs `opendap` with its plugins), or call them by path. Host prerequisites: `env/setup.sh` (Lima, QEMU; zig and cargo-zigbuild for `opendap cross`). Process: [development workflow](../env/docs/guides/maintainers/development-workflow.md).

## Layout

- `bin/` — the tools
- `odw/` — the engines that are modules of the `odw` package, run by their `bin/` entry point through the root's Python project: `image/` (`odw image`: `profiles.py`, which reads blackbird's `os/image/profiles.toml`, `build.py`, `vm.py`, `cli.py`) and `security_check.py`; their pytest tests are in `tests/odw/`
- `tools.toml` — the tools this root declares to the maintainers' umbrella command
- `tests/cli.sh` — every tool's command-line contract (`--help`, an unknown flag, `--json`, `--dry-run`), on temporary folders; run by pre-commit
- `docs/` — requirements

## License

This folder follows the [REUSE](https://reuse.software) layout: license texts live in the root's `LICENSES/` and the root's `REUSE.toml` maps each path to its license.

- Default: **GNU GPL v3.0 or later** (`GPL-3.0-or-later`)
- Markdown files and `docs/`: **Creative Commons Attribution-ShareAlike 4.0** (`CC-BY-SA-4.0`)

Copyright © 2026 The OpenDAP Project.
