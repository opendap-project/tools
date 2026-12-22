# Crate folders

- **Status:** Accepted ([RFC 0022](https://github.com/opendap-project/rfcs/blob/main/text/0022-crate-folders-are-crate-names.md))
- **Applies to:** every OpenDAP repository that holds Rust

A Rust crate's folder is its name. The tool `odw crates check` and the shared hook `crate-folders` hold every repository to it.

## Rule

1. Every Cargo workspace declares its crate prefix in its root manifest:

   ```toml
   [workspace.metadata.opendap]
   crate-prefix = "blackbird"
   ```

2. A member whose folder is `<path>`, relative to the workspace root, is named `<crate-prefix>-<path>` with each `/` written `-`. The crate at the workspace root itself is named `<crate-prefix>`.
3. No kind level: `crates/`, `packages/` and `libs/` never sit between a context and its crates. A context's layers are its folders (`composer/model`, `composer/core`, `composer/adapters/smithay`, `composer/bin`).

| Workspace | `crate-prefix` | Example |
|---|---|---|
| `blackbird/` | `blackbird` | `ui/forms` → `blackbird-ui-forms` |
| `host/` | `opendap-host` | `transports/ssh` → `opendap-host-transports-ssh` |
| `tools/workspace/` | `odw` | `dispatch` → `odw-dispatch` |

## Check

`odw crates check [PATH] [--json]` reads every tracked `Cargo.toml` of the git repository that holds `PATH` (default: the current folder); manifests under `tests/fixtures/` are fixtures, not crates. Results, as [`opendap.check-result/v1`](../../../schemas/check-result.schema.json) with `--json`:

| Rule | Verdict | When |
|---|---|---|
| `crates.in-place` | pass | the crate's name is the one its folder gives |
| `crates.off-folder` | fail | the name and the folder disagree; the message names the folder the name implies, or says the name lacks the prefix |
| `crates.kind-level` | fail | a `crates/`, `packages/` or `libs/` folder holds the crate |
| `crates.no-prefix` | fail | a Cargo workspace declares no `crate-prefix` |
| `crates.no-workspace` | fail | a package sits in no Cargo workspace |
| `crates.unreadable` | fail | a `Cargo.toml` does not parse |

Exit status: 0 when nothing fails, 1 when a rule fails, 2 on usage (not a git repository).

## Hook

`crate-folders` (`.pre-commit-hooks.yaml`, entry `workspace/hooks/crate-folders.sh`) runs the same engine from the hook's checkout, so a repository needs no `odw` on its `PATH`; it runs on every commit that changes a `Cargo.toml`. Python 3.11 or later.
