"""Tests for the fab package's board steps (pcb/fab/): the stack-up drawing, the fab notes and, with KiCad's
Python, the board facts and the paste copy without the parts not fitted.

Run from the fab folder: python3 -m unittest discover tests
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest

for _k in [k for k in os.environ if k.startswith("GIT_")]:   # tests never inherit a hook's GIT_* (HL-64)
    del os.environ[_k]

HERE = os.path.dirname(os.path.abspath(__file__))
FAB = os.path.dirname(HERE)
PCB = os.path.dirname(FAB)
sys.path.insert(0, FAB)

import drillpairs  # noqa: E402
import notes  # noqa: E402
import stackdraw  # noqa: E402

FLEX4 = os.path.join(PCB, "stackup", "tests", "fixtures", "flex-4l.toml")
RIGID = os.path.join(PCB, "stackup", "tests", "fixtures", "fixture.toml")
FLEX_PCB = os.path.join(PCB, "craft", "tests", "fixtures", "flex-good.kicad_pcb")
KICAD_PY = os.environ.get("KICAD_PYTHON", "/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/"
                          "Versions/Current/bin/python3")
FACTS = {"board": "b.kicad_pcb", "variant": "(base)", "copper_layers": 4, "thickness_mm": 0.28, "finish": "ENIG",
         "parts": 3, "vias": [], "vias_in_pads": 0, "tracks": 0,
         "dnp": [{"ref": "C5", "value": "DNP", "side": "front", "fpid": "Capacitor_SMD:C_0201_0603Metric",
                  "paste_items": 2}]}
NOTES = """version = 1
title = "Test board"
[[question]]
id = "Q1"
text = "Confirm the stack-up."
sources = "S-01"
[[note]]
section = "Build"
text = "Finished thickness {thickness_mm} mm."
sources = "S-02"
confirm = "Q1"
[[note]]
section = "Build"
text = "IPC-6013 Class 2."
sources = "S-03"
"""


def load(path):
    with open(path, "rb") as fh:
        return tomllib.load(fh)


class StackDraw(unittest.TestCase):
    def test_drill_pairs_come_from_the_build(self):
        stack = {"build": "HDI 2+N+2, 6 layers: stacked laser L1-L2-L3 and L6-L5-L4, through vias L1-L6"}
        self.assertEqual(stackdraw.drill_pairs(stack),
                         ["L1-L2 laser", "L2-L3 laser", "L6-L5 laser", "L5-L4 laser", "L1-L6 through"])
        self.assertEqual(stackdraw.drill_pairs({"build": "8 layers, laser vias L1-L2 and L8-L7, through vias L1-L8"}),
                         ["L1-L2 laser", "L8-L7 laser", "L1-L8 through"])

    def test_flex_drawing_has_main_layers_regions_and_classes(self):
        stack = load(FLEX4)
        svg = stackdraw.stackup_svg(stack, "Flex")
        for lay in stackdraw.main_layers(stack):
            self.assertIn(">%s  " % lay["name"], svg)
        self.assertNotIn(">Stiffener  ", svg)                    # region-only: in the regions, not the stack
        self.assertIn("stiffened tail: 0.530 mm  (adds Tape, Stiffener)", svg)
        self.assertIn("D90-L2", svg)
        self.assertIn("coverlay: ", svg)

    def test_rigid_v1_drawing(self):
        svg = stackdraw.stackup_svg(load(RIGID))
        self.assertNotIn("Regions", svg)
        for c in load(RIGID)["class"]:
            self.assertIn(c["name"], svg)

    def test_draw_writes_svg_and_pdf_or_warns(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = stackdraw.draw(FLEX4, os.path.join(tmp, "s.svg"), "T")
            self.assertTrue(all(os.path.exists(p) for p in out))
            self.assertEqual(len(out), 2 if shutil.which("rsvg-convert") else 1)


class Notes(unittest.TestCase):
    def notes_file(self, text=NOTES):
        fd, path = tempfile.mkstemp(suffix=".toml")
        with os.fdopen(fd, "w") as fh:
            fh.write(text)
        self.addCleanup(os.remove, path)
        return path

    def test_notes_mark_what_the_fab_must_confirm(self):
        md = notes.render(FACTS, FLEX4, self.notes_file(), "r1", stackup_file="b-stackup.svg")
        self.assertIn("# Test board: fabrication and assembly notes", md)
        self.assertIn("- Finished thickness 0.280 mm. (S-02) **To confirm with the fab (Q1).**", md)
        self.assertIn("- IPC-6013 Class 2. (S-03)\n", md)
        self.assertIn("| C5 | DNP | front |", md)
        self.assertIn("- **Q1.** Confirm the stack-up. (S-01)", md)
        self.assertIn("## Vias", md)

    def test_a_note_must_confirm_a_listed_question(self):
        with self.assertRaises(ValueError):
            notes.render(FACTS, None, self.notes_file(NOTES.replace('confirm = "Q1"', 'confirm = "Q9"')), "r1")

    def test_without_notes_or_stackup(self):
        md = notes.render(dict(FACTS, dnp=[]), None, None, "")
        self.assertIn("# b.kicad_pcb: fabrication and assembly notes", md)
        self.assertIn("Every part is fitted.", md)
        self.assertNotIn("Questions for the fab", md)

    def test_flex_section(self):
        doc = {"process": "flex", "stiffeners": [{"layer": "B.Stiffener.FR4", "thickness_mm": ["0.2"]}],
               "bends": [{"name": "BEND1_R1.7_A180_S", "radius_mm": 1.7, "angle_deg": 180.0, "type": "static"}]}
        md = notes.render(FACTS, None, None, "r1", flex_doc=doc)
        self.assertIn("| B.Stiffener.FR4 | 0.2 mm |", md)
        self.assertIn("| BEND1_R1.7_A180_S | 1.7 mm | 180 deg | static |", md)
        self.assertNotIn("Flexible circuit", notes.render(FACTS, None, None, "r1", flex_doc=dict(doc, process="rigid")))
        twice = dict(doc, stiffeners=[{"layer": "B.Stiffener.FR4", "thickness_mm": ["0.2", "0.2", "0.1"]},
                                      {"layer": "F.Stiffener.PI", "thickness_mm": []}])
        md = notes.render(FACTS, None, None, "r1", flex_doc=twice)
        self.assertIn("| B.Stiffener.FR4 | 0.2, 0.1 mm |", md)
        self.assertIn("| F.Stiffener.PI | not drawn |", md)


@unittest.skipUnless(os.path.exists(KICAD_PY), "KiCad's Python not found")
class DrillPairs(unittest.TestCase):
    VIAS = [{"from": "F.Cu", "to": "B.Cu", "drill_mm": 0.2, "type": "1", "count": 9},
            {"from": "In3.Cu", "to": "In4.Cu", "drill_mm": 0.125, "type": "2", "count": 3},
            {"from": "In4.Cu", "to": "B.Cu", "drill_mm": 0.1, "type": "2", "count": 3}]

    def test_every_pair_but_the_through_pair_needs_its_file(self):
        self.assertEqual(drillpairs.pairs(self.VIAS, 6), [("In3.Cu", "In4.Cu"), ("In4.Cu", "B.Cu")])
        files = ["b-PTH.drl", "b-NPTH.drl", "b-in4-back.drl"]
        self.assertEqual(drillpairs.missing("b", self.VIAS, 6, files), [("In3.Cu", "In4.Cu")])
        self.assertEqual(drillpairs.missing("b", self.VIAS, 6, files + ["b-in3-in4.drl"]), [])

    def test_a_through_only_board_needs_no_pair_file(self):
        self.assertEqual(drillpairs.missing("b", self.VIAS[:1], 6, ["b.drl"]), [])

    def test_vias_read_from_the_board_file(self):
        text = ('(kicad_pcb\n\t(via\n\t\t(at 1 2)\n\t\t(layers "F.Cu" "B.Cu")\n\t)\n'
                '\t(via micro\n\t\t(at 1 2)\n\t\t(layers "In4.Cu" "B.Cu")\n\t)\n)')
        self.assertEqual(drillpairs.board_vias(text), [{"from": "F.Cu", "to": "B.Cu"}, {"from": "In4.Cu", "to": "B.Cu"}])
        self.assertEqual(drillpairs.pairs(drillpairs.board_vias(text), 2), [("In4.Cu", "B.Cu")])

    def test_another_boards_file_does_not_count(self):
        self.assertEqual(drillpairs.missing("b", self.VIAS[2:], 6, ["c-in4-back.drl"]), [("In4.Cu", "B.Cu")])


class Board(unittest.TestCase):
    def test_facts_and_paste_without_the_parts_not_fitted(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "src")
            os.makedirs(src)
            pcb = os.path.join(src, "b.kicad_pcb")
            mark = ("import pcbnew, sys\nb = pcbnew.LoadBoard(sys.argv[1])\n"
                    "[fp.SetDNP(True) for fp in b.GetFootprints() if fp.GetReference() == 'R1']\n"
                    "pcbnew.SaveBoard(sys.argv[1], b)\n")
            shutil.copy(FLEX_PCB, pcb)
            subprocess.run([KICAD_PY, "-I", "-c", mark, pcb], check=True, capture_output=True, cwd=tmp)
            out = os.path.join(tmp, "out")
            r = subprocess.run([KICAD_PY, "-I", os.path.join(FAB, "board.py"), pcb, out], capture_output=True,
                               text=True, cwd=tmp)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(os.path.join(out, "board-facts.json")) as fh:
                facts = json.load(fh)
            self.assertEqual([d["ref"] for d in facts["dnp"]], ["R1"])
            self.assertGreater(facts["dnp"][0]["paste_items"], 0)
            self.assertEqual(facts["copper_layers"], 2)
            self.assertEqual(facts["variant"], "(base)")
            with open(os.path.join(out, "b.kicad_pcb")) as fh:
                text = fh.read()
            r1 = text[text.index('"Reference" "R1"') - 2000:]
            self.assertEqual(text.count("Paste"), open(pcb).read().count("Paste") - facts["dnp"][0]["paste_items"])
            self.assertTrue(r1)


class Interchange(unittest.TestCase):
    """The package's interchange files: STEP and IPC-2581 warn when they fail; the IPC-D-356 netlist, which the
    fab tests the bare board against, stops the package."""

    def test_ipcd356_netlist_ships_beside_ipc2581(self):
        sys.path.insert(0, PCB)
        import fab as engine
        p = type("P", (), {"cli": "kicad-cli", "name": "b", "pcb": "b.kicad_pcb"})()
        steps = {a[3]: (a, warn) for a, warn in engine.interchange(p, "/out")}
        self.assertEqual(steps["ipcd356"][0], ["kicad-cli", "pcb", "export", "ipcd356", "--output", "/out/b.d356",
                                                "b.kicad_pcb"])
        self.assertIsNone(steps["ipcd356"][1])
        self.assertEqual(steps["ipc2581"][0][-2:], ["/out/b.xml", "b.kicad_pcb"])
        self.assertTrue(steps["ipc2581"][1] and steps["step"][1])


if __name__ == "__main__":
    unittest.main()
