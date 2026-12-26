# Toolkit image

Tools to build Blackbird OS images and the software that goes into them, for the platform's maintainers.

## Working here

- Requirements are edited in the tools root's `docs/requirements/requirements.toml` (HL-71); its README is rendered with `odw req render` and never edited by hand.
- One tool per task: an `odw-<tool>` executable in `bin/`, declared in `tools.toml` and run as `odw <tool>`; `bin/odapkit-<tool>` is a link to it for the old name (HL-72).
- Find blackbird's folders with `blackbird_dir` and other repositories with `repo_dir` (`lib/odapkit.sh`: a variable, else a row of a `repos.tsv` this user owns), never by relative paths; pass their content to builds as inputs, never write them into another repository's definition.
- `tests/cli.sh` is the command-line contract of every tool here (no device, VM or network); run it after changing a tool.
