# Licensing check

- **Status:** Accepted
- **Applies to:** every public OpenDAP repository

The license policy of everything OpenDAP publishes is data: `templates/licensing.toml` of the [workspace](https://github.com/opendap-project/workspace/blob/main/templates/licensing.toml). The contributor guide's "Licensing" rule states it in words; `odw license policy` prints it as a table; `odw license check` holds a repository's [REUSE](https://reuse.software) layout to it.

## Policy format (`opendap.licensing/v1`)

| Key | Type | Meaning |
|---|---|---|
| `schema` | `"opendap.licensing/v1"` | the format |
| `copyright` | string | the holder of OpenDAP's own content (`The OpenDAP Project`) |
| `principle` | string, optional | the sentence the table is shown with |
| `[[kind]]` `id` | string | a kind of content |
| `[[kind]]` `content` | string | what the kind covers, as the contributor guide says it |
| `[[kind]]` `spdx` | SPDX identifier | its license |
| `[[kind]]` `paths` | list of glob patterns, optional | annotation paths that always hold that kind, wherever the `REUSE.toml` sits (`*.md`, `*.schema.json`) |

A policy without its schema, holder or kinds, or with a kind that lacks `id`, `content` or `spdx`, is `licensing.policy_invalid` (exit 2).

## `odw license check [PATH] [--policy FILE] [--policy-only] [--json]`

PATH is a repository or a folder of one (default: the current folder). The policy is `--policy`, else `templates/licensing.toml` of the workspace that holds PATH (`ODAP_WORKSPACE_DIR` overrides the search); none is `licensing.policy_not_found` (exit 2).

| Result | Verdict | When |
|---|---|---|
| `licensing.reuse-lint` | pass, fail | `reuse lint` (`$ODAP_REUSE`, else `reuse` on `PATH`) on PATH; skipped with `--policy-only`; no `reuse` is `licensing.reuse_not_found` (exit 2) |
| `licensing.in-policy:<REUSE.toml>#<n>` | pass | the annotation is OpenDAP's own content and in the policy |
| `licensing.not-in-policy:…` | fail | own content whose SPDX expression names a license outside the policy |
| `licensing.kind-mismatch:…:<path>` | fail | own content whose path matches a kind's `paths` but carries another license than the kind's |
| `licensing.third-party:…` | info | a copyright holder other than the policy's: what others add is theirs to license, so it is not checked |
| `licensing.unreadable:<REUSE.toml>` | fail | a `REUSE.toml` that does not parse |

Every `REUSE.toml` under PATH is read: git's tracked and not-ignored files, or every file outside a git work tree; those under `tests/fixtures/` are skipped. An annotation is OpenDAP's own content when every `SPDX-FileCopyrightText` names the policy's holder. `--json` prints `opendap.check-result/v1`.

## `odw license policy [--policy FILE] [--json]`

The policy as a Markdown table (Content, SPDX identifier) with its copyright line and principle; `--json` prints the policy document itself.

Exit status: 0 compliant (or the policy printed), 1 a check failed, 2 usage error. Errors carry a dotted code, a hint and a fix, and with `--json` an `opendap.error/v1` document on stdout.
