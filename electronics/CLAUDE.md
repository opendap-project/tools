# Toolkit electronics

Electronics tooling for OpenDAP: the craft checks (`odw craft`), the schematic generator (`odw sch`), the layer stack (`odw stackup`), board variants (`odw variant`), composed rule files (`odw dru`), staged autorouting as route data (`odw route`), the KiCad library generators (`odw library`) and the engines of the shared KiCad hooks.

## Working here

- CRAFT rules (levels, limits, the text of the standard's rule tables) are edited only in `craft/rules.toml`: the checks read it and `odw craft rules render` writes the standard's tables from it. Copy values from the standard and its sources; never add a limit the rule's row does not state.
- Each engine keeps its tests beside it (`craft/tests`, `library/tests`, `pcb/craft/tests`, `pcb/dru/tests`, `schematic/craft/tests`, `schematic/gen/tests`, `pcb/stackup/tests`, `pcb/panel/tests`, `pcb/probe/tests`, `pcb/silk/tests`, `pcb/route/tests`, `pcb/stencil/tests`, `variant/tests`), run with `python3 -m unittest discover tests` from the engine's folder; `tests/` holds the folder's command-line contract.
- The engines load the shared helpers through core's `clihost.py` and read KiCad files through core's `kicad/sexpr.py`; `odw stackup` and `odw component` run in the tools root's uv project with its `engines` group.
