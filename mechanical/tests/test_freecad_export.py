"""freecad_export.py (HL-36): one STEP solid from a FreeCAD document's top-level solids, with its mass properties.

Runs FreeCAD's headless interpreter (freecadcmd) on a document it builds: a 10 x 20 x 30 mm box, and a second box
used inside a boolean, so only the top-level object is exported.
Skipped where FreeCAD is not installed (found as odw render finds it).
Run from the repository root: uv run pytest mechanical/tests/test_freecad_export.py
"""
import os
import pathlib
import re
import shutil
import subprocess

import pytest

EXPORT = pathlib.Path(__file__).resolve().parents[1] / "freecad_export.py"
# odw render's order (render/cad.py freecadcmd): $ODAP_FREECADCMD, else FreeCAD.app's, else PATH.
APP = "/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd"
FREECAD = os.environ.get("ODAP_FREECADCMD") or (APP if os.access(APP, os.X_OK) else None) \
    or shutil.which("freecadcmd") or shutil.which("FreeCADCmd")
pytestmark = pytest.mark.skipif(not FREECAD, reason="FreeCAD's freecadcmd is not installed")
# Under a pre-commit hook git exports GIT_DIR and others; nothing here runs git, but FreeCAD inherits the environment.
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}

MAKE = """
import sys
import FreeCAD
doc = FreeCAD.newDocument("t")
base = doc.addObject("Part::Box", "Base")
base.Length, base.Width, base.Height = {length}, 20, 30
tool = doc.addObject("Part::Box", "Tool")
tool.Length = tool.Width = tool.Height = 5
cut = doc.addObject("Part::Cut", "Cut")
cut.Base, cut.Tool = base, tool
doc.recompute()
doc.saveAs(sys.argv[-1])
"""
EMPTY = """
import sys
import FreeCAD
doc = FreeCAD.newDocument("e")
doc.saveAs(sys.argv[-1])
"""


def freecad(script, *args, tmp):
    s = tmp / "script.py"
    s.write_text(script)
    return subprocess.run([FREECAD, str(s), "--", *map(str, args)], capture_output=True, text=True, env=ENV,
                          stdin=subprocess.DEVNULL, timeout=300)


def test_exports_the_top_level_solid_with_its_mass_properties(tmp_path):
    doc, step = tmp_path / "part.FCStd", tmp_path / "part.step"
    assert freecad(MAKE.format(length=10), doc, tmp=tmp_path).returncode == 0
    r = subprocess.run([FREECAD, str(EXPORT), "--", str(doc), str(step)], capture_output=True, text=True, env=ENV,
                       stdin=subprocess.DEVNULL, timeout=300)
    assert r.returncode == 0, r.stderr
    m = re.search(r"solids=(\d+) volume_mm3=([\d.]+) center_of_mass_mm=\(([-\d.]+), ([-\d.]+), ([-\d.]+)\)",
                  r.stdout + r.stderr)
    assert m, r.stdout + r.stderr
    # The box minus the 5 mm cube at its origin corner: only the Cut is top level, not its two boxes.
    assert int(m[1]) == 1
    assert float(m[2]) == pytest.approx(10 * 20 * 30 - 5 ** 3, abs=1e-3)
    assert step.read_text(errors="replace").startswith("ISO-10303-21;")


def test_a_document_without_a_solid_is_refused(tmp_path):
    doc, step = tmp_path / "empty.FCStd", tmp_path / "empty.step"
    assert freecad(EMPTY, doc, tmp=tmp_path).returncode == 0
    r = subprocess.run([FREECAD, str(EXPORT), "--", str(doc), str(step)], capture_output=True, text=True, env=ENV,
                       stdin=subprocess.DEVNULL, timeout=300)
    assert r.returncode == 1 and "no solid top-level objects" in r.stdout + r.stderr
    assert not step.exists()
