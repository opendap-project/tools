# tools

One folder per domain: `core/`, `documentation/`, `electronics/`, `env/`, `image/`, `measure/`, `mechanical/`, `parts/`, `schemas/`, `sim/` and `workspace/`. `host/` (the `odapkit` alias) is what is left of a former repository; `odap-inject` moved to Blackbird (`testing/inject`, HL-74).

<!-- >>> odapkit sync: managed block from the workspace templates; edit them, not this block -->
Part of [OpenDAP](https://github.com/opendap-project). This repository is Open Source.

Contributor rules (English, confirmed information only, REUSE licensing, the `docs/` layout and its skills): the [contributor guide](https://github.com/opendap-project/.github/blob/main/CONTRIBUTING.md).
<!-- <<< odapkit sync -->

## Working here

- Each folder has its own `CLAUDE.md` with its rules; read the one for the folder you change.
- Every OpenDAP repository pins the shared hooks (`.pre-commit-hooks.yaml`, entries in `workspace/hooks/` and `electronics/`) by tag: changing a hook means a new tag and updating the pins; this repository runs its own hooks with `repo: local`.
- Tests never inherit a hook's `GIT_*` variables: each language's protection is in the README's [rule](README.md#tests-never-inherit-a-hooks-git-variables), and `odw audit` flags a test file that runs git without it.
- Requirements are edited in `docs/requirements/requirements.toml` at this root (one file for every folder, HL-71); its README is rendered with `odw req render` and never edited by hand.
