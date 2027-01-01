# Toolkit image

Tools to build Blackbird OS images and check them, for the platform's maintainers. The developer commands (cross-builds, the sysroot's install, deploy, the development key, a derivative's image build) are `opendap` commands in the host repository: never add them back here, and never make them call `odw`.

## Working here

- Requirements are edited in the tools root's `docs/requirements/requirements.toml` (HL-71); its README is rendered with `odw req render` and never edited by hand.
- One tool per task: an `odw-<tool>` executable in `bin/`, declared in `tools.toml` and run as `odw <tool>`.
- Find blackbird's folders with `blackbird_dir` and other repositories with `repo_dir` (`odw.image.profiles.blackbird_dir` over core's `odw.workspace.repo_dir`: a variable, else a row of a workspace manifest this user owns), never by relative paths; pass their content to builds as inputs, never write them into another repository's definition.
- A profile's inputs from other repositories are data in blackbird's `os/image/profiles.toml` (shared with `opendap image build`), never a case in the engine; outputs are named from the profile's `mkosi.conf`.
- `tests/cli.sh` is the command-line contract of every tool here (no device, VM or network); run it after changing a tool.
