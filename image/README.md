# Toolkit image

Tools to build Blackbird OS images and the software that goes into them, for the platform's maintainers. Part of the OpenDAP Developer Toolkit, which is a set of repositories, each with the tools of one domain.

Each tool is an `odw-<tool>` executable in `bin/`, run as `odw <tool>` ([command standard](../core/docs/specs/command-standard.md)); `odw help` lists them, `--help` describes each. Each does one thing, finds the repositories it works on through the workspace's `repos.tsv`, only one this user owns (or `ODAP_<REPOSITORY>_DIR`), and prints its result on stdout. Exit status is 0 on success, 1 on failure and 2 on a usage error (an unknown flag included). Each tool is declared in `tools.toml`, whose summary is the first line of its `--help`; errors carry a stable dotted code, a hint and a fix (a command), from the [shared helpers](../core/docs/specs/cli-conformance.md#shared-helper). Every command that changes state takes `--dry-run`, which names what it would do and changes nothing; `--json` prints one document with a `schema` (below), and errors as `opendap.error/v1`.

| Tool | Does |
|---|---|
| `odw image build [PROFILE] [--bsp PATH]` | Builds a Blackbird OS image profile (default `qemu`) with mkosi in the image build VM. It passes the profile's inputs from other repositories as `odw/image/profiles.toml` lists them, with no case per profile: the board support package (`--bsp` replaces it), the development key (only with the profile's own support package, never with another board's) and Blackbird UI's fonts; for `qemu`, the virtual board's support package and the development key. While it builds, the output has a `.building` marker beside it (`odap-vdev status` reports it). It prints the output's path. `--dry-run` checks the profile and its inputs and names the mkosi command |
| `odw image path [PROFILE]`, `odw image vm start\|stop\|status\|shell` | Where an output is, named from the profile's own `mkosi.conf` (`Output=`, `Format=`, `CompressOutput=`); the build VM (Lima, created on first use from `env/build-vm.yaml` with this workspace mounted). It holds its CPUs and memory while it runs, so it stops itself after `ODAP_BUILD_VM_IDLE` minutes (default 10, `0`: never) with no build and no shell into it, and starts again on the next use. Its watcher sleeps until the last use would expire instead of polling at a fixed rate. `path --json`: `opendap.image-output/v1`; `vm status --json`: `opendap.build-vm/v1` |
| `odw sysroot install [--no-build] [--dry-run]`, `odw sysroot path [--json]` | The cross-compilation sysroot, from the image's own packages, in a case-sensitive volume on macOS (`opendap.sysroot/v1`) |
| `odw cross [--dry-run [--json]] <cargo args>` | Cross-builds the Cargo workspace in the current directory for aarch64 against the sysroot (cargo-zigbuild, the image's glibc); its own flags come before the cargo subcommand. `--dry-run` prints the cargo command (`opendap.cross-command/v1`) |
| `odw deploy [--debug] [--dry-run] [--json] [--extension NAME] [crate…]` | Deploys the current Cargo workspace's binaries to a running device as a development system extension (`odap-dev-<extension>`). Each deployable crate declares `[package.metadata.opendap.deploy]` `extension` and `restart` in its own `Cargo.toml`, so one workspace holds several extensions; the default is every crate of `--extension` (default `system`), and named crates must share one extension. A `Cargo.toml` with `[workspace.metadata.odap]` still names the defaults, with the extension named after its folder. `--json`: `opendap.deploy/v1` |
| `odw dev-key [create\|path\|tree] [--dry-run] [--json]` | The development SSH key that `qemu` images accept, kept host-wide in `~/.local/share/opendap/dev-ssh` (`opendap.dev-key/v1`) |
| `odw security-check [--json] [--dry-run]` | Checks built images' package manifests against Debian's security, updates and backports archives; `--json` prints `opendap.check-result/v1`, `--dry-run` does not record the run |

Run them as `odw <tool>` (`env/setup.sh` links `odw` into `~/.local/bin`), or call them by path. Host prerequisites: `env/setup.sh` (Lima, zig, cargo-zigbuild, QEMU). Process: [development workflow](../env/docs/guides/maintainers/development-workflow.md).

## Layout

- `bin/` — the tools
- `odw/` — the engines that are modules of the `odw` package, run by their `bin/` entry point through the root's Python project: `image/` (`odw image`: `profiles.py` with its `profiles.toml`, `build.py`, `vm.py`, `cli.py`) and `security_check.py`; their pytest tests are in `tests/odw/`
- `lib/odapkit.sh` — what the shell tools (`cross`, `deploy`, `dev-key`, `sysroot`) share: `--help`, the error and flag helpers (core's `lib/cli.sh`: `core/` of the same repository when this checkout is one of its folders (the merged `tools` root), else `$ODAP_TOOLS_DIR/core` (`odw` exports `ODAP_TOOLS_DIR`), else `core/` of the `tools` row of `repos.tsv`; `tests/test_host_lookup.py` builds each case), finding repositories, host-wide paths
- `tools.toml` — the tools this root declares to the maintainers' umbrella command
- `tests/cli.sh` — every tool's command-line contract (`--help`, an unknown flag, `--json`, `--dry-run`), on temporary folders; run by pre-commit
- `docs/` — requirements

## License

This repository follows the [REUSE](https://reuse.software) layout: license texts live in `LICENSES/` and `REUSE.toml` maps each path to its license.

- Default: **GNU GPL v3.0 or later** (`GPL-3.0-or-later`)
- Markdown files and `docs/`: **Creative Commons Attribution-ShareAlike 4.0** (`CC-BY-SA-4.0`)

Copyright © 2026 The OpenDAP Project.
