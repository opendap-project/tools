# Toolkit image

Tools to build Blackbird OS images and the software that goes into them, for the platform's maintainers.

## Working here

- Requirements are edited in the tools root's `docs/requirements/requirements.toml` (HL-71); its README is rendered with `odw req render` and never edited by hand.
- One tool per task: an `odw-<tool>` executable in `bin/`, declared in `tools.toml` and run as `odw <tool>`.
- Find blackbird's folders with `blackbird_dir` and other repositories with `repo_dir` (Python: `odw.image.profiles.blackbird_dir` over core's `odw.workspace.repo_dir`; shell: `lib/odapkit.sh`; a variable, else a row of a `repos.tsv` this user owns), never by relative paths; pass their content to builds as inputs, never write them into another repository's definition.
- A profile's inputs from other repositories are data in `odw/image/profiles.toml`, never a case in the engine; outputs are named from the profile's `mkosi.conf`.
- `tests/cli.sh` is the command-line contract of every tool here (no device, VM or network); run it after changing a tool.
