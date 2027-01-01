# Toolkit mechanical

Mechanical tooling for OpenDAP: exports from FreeCAD, interference checks between STEP bodies (`odw mech`), and the CAD adapters of `odw render`.

## Layout

- `freecad_export.py` — exports a FreeCAD document as one STEP solid (the component as a single body) and prints its mass properties; run with FreeCAD's headless interpreter: `freecadcmd mechanical/freecad_export.py -- INPUT.FCStd OUTPUT.step`
- `render/cad.py` — `odw render`'s FreeCAD and Blender adapters (the dispatcher is core's `render/`)
- `interfere/` — `odw mech interfere SPEC.toml [--json] [--report FILE] [--threads N]`: interference and clearance between STEP bodies, measured with FreeCAD's headless interpreter, as an evaluation matrix (each item pair, its common volume, its distance and a verdict: fail, tight or allowed). The spec (`opendap.interfere-spec/v1`) names the bodies (a STEP, a translation, and whether each of its solids is an item), the pairs with their clearance and the contacts allowed by design; `report.py` documents it. The worker runs at nice 10 and, on macOS, at the background QoS, and measures only the items whose box meets a face of the other body or lies inside it. Exit 1 on a fail.

## License

This folder follows the [REUSE](https://reuse.software) layout: license texts live in the root's `LICENSES/` and the root's `REUSE.toml` maps each path to its license.

- Default: **GNU GPL v3.0 or later** (`GPL-3.0-or-later`)
- Markdown files and `docs/`: **Creative Commons Attribution-ShareAlike 4.0** (`CC-BY-SA-4.0`)

Copyright © 2026 The OpenDAP Project.
