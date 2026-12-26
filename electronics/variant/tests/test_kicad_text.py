"""odw variant: the KiCad S-expression edits (idempotent, only the named variant touched, nothing written keeps
every byte), output normalisation and project paths (no KiCad).
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

import varianttest  # noqa: F401  (the paths: electronics/variant on sys.path; GIT_* dropped)
from varianttest import ROOT, BOARD, read
import build  # noqa: E402
import kicad  # noqa: E402


SCH = '''(kicad_sch (version 20260306)
(symbol (lib_id "Device:R") (at 1 1 0) (dnp no) (uuid "a")
  (property "Reference" "R1" (at 0 0 0))
  (instances (project "p" (path "/x" (reference "R1") (unit 1) (variant (name "old") (dnp yes))) (path "/y" (reference "R9") (unit 1)))))
(symbol (lib_id "Device:R") (at 2 2 0) (dnp no) (uuid "b")
  (instances (project "p" (path "/x" (reference "R2") (unit 1) (variant (name "v") (dnp yes))))))
)
'''
PCB = '''(kicad_pcb
\t(version 20260206)
\t(footprint "R"
\t\t(property "Reference" "R1" (at 0 0 0))
\t\t(attr smd)
\t)
\t(footprint "R"
\t\t(property "Reference" "R2" (at 0 0 0))
\t)
)
'''


class SExpressions(unittest.TestCase):
    def test_schematic_variant_data_replaces_its_own_name_only(self):
        out = kicad.write_sch_variant(SCH, "v", {"R1": (True, {"Value": 'say "0"'}), "R2": (None, {})})
        self.assertIn('(reference "R1") (unit 1) (variant (name "old") (dnp yes)) (variant (name "v") (dnp yes) '
                      '(field (name "Value") (value "say \\"0\\"")))', out)
        self.assertEqual(kicad.write_sch_variant(out, "v", {"R1": (True, {"Value": 'say "0"'})}), out)
        self.assertIn('(reference "R2") (unit 1))', out)                  # stale data of "v" removed
        self.assertIn('(reference "R9") (unit 1))', out)                  # not planned: untouched
        self.assertEqual(kicad.write_sch_variant(SCH, "v", {}), SCH)

    def test_writing_nothing_keeps_every_byte(self):
        # the fixture project's own files: a plan with no data, or no refs, is no edit (core/kicad/sexpr_span.py)
        for name in sorted(os.listdir(os.path.join(BOARD, "hardware", "tiny"))):
            path = os.path.join(BOARD, "hardware", "tiny", name)
            if not name.endswith((".kicad_sch", ".kicad_pcb")):
                continue
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            if name.endswith(".kicad_sch"):
                self.assertEqual(kicad.write_sch_variant(text, "v", {"R1": (None, {}), "nope": (True, {})}), text)
                self.assertEqual(kicad.drop_symbols(text, set()), (text, set()), name)
            else:
                self.assertEqual(build._set_dnp_attr(text, {}), text, name)
                once = kicad.write_pcb_variant(text, "v", "d", {})
                self.assertEqual(kicad.write_pcb_variant(once, "v", "d", {}), once, name)

    def test_drop_symbols_needs_every_instance(self):
        out, gone = kicad.drop_symbols(SCH, {"R1", "R2"})
        self.assertEqual(gone, {"R2"})                                    # R1 also has instance R9
        self.assertIn('"R1"', out)
        self.assertNotIn('"R2"', out)

    def test_board_variant_data_and_list(self):
        out = kicad.write_pcb_variant(PCB, "v", "desc", {"R2": (True, {"Value": "0R"})})
        self.assertEqual(kicad.pcb_variant_names(out), ["v"])
        self.assertIn('(variant (name "v") (dnp yes) (field (name "Value") (value "0R")))', out)
        again = kicad.write_pcb_variant(out, "v", "desc", {"R2": (True, {"Value": "0R"})})
        self.assertEqual(again, out)                                      # idempotent
        self.assertEqual(kicad.footprint_refs(out)[1][1][1], "R2")


class Normalize(unittest.TestCase):
    """What makes two builds identical: no dates, no absolute paths, check findings in a fixed order."""

    def test_reports_pdf_and_svg(self):
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import build
        with tempfile.TemporaryDirectory() as tmp:
            outs = []
            for n, (order, date) in enumerate([((1, 2), "07:17:42"), ((2, 1), "08:01:09")]):
                rep = os.path.join(tmp, f"r{n}.json")
                with open(rep, "w") as f:
                    pair = ["Pad 1 [GND] of R1 on F.Cu", "Pad 2 [GND] of C1 on F.Cu"][:: 1 if n else -1]
                    json.dump({"date": date, "source": f"/abs/{n}/x.kicad_pcb",
                               "violations": [{"type": f"t{i}"} for i in order] + [
                                   {"type": "assertion_failure", "severity": "warning",
                                    "description": "Assertion failure (rule 'R')",
                                    "items": [{"description": f"Segment of C{n + k} on F.Silkscreen",
                                               "pos": {"x": 1.0, "y": 2.0 + n}, "uuid": f"u{n}{k}"}]}
                                   for k in range(2)],
                               "unconnected_items": [{"type": "unconnected_items", "severity": "error",
                                                      "items": [{"description": d} for d in pair]}]}, f)
                pdf = os.path.join(tmp, f"p{n}.pdf")
                with open(pdf, "wb") as f:
                    f.write(b"%PDF-1.5\n/CreationDate (D:2026:10:27:" + date.encode() + b")\n")
                svg = os.path.join(tmp, f"s{n}.svg")
                with open(svg, "w") as f:
                    f.write(f"<title>SVG Image created as x.svg date 2026-10-27T{date} </title>")
                for p in (rep, pdf, svg):
                    build.normalize(p)
                outs.append([build.sha256(p) for p in (rep, pdf, svg)])
            self.assertEqual(outs[0], outs[1])
            rep = json.loads(read(os.path.join(tmp, "r0.json")))
            self.assertEqual(rep["unconnected_items"], [{"net": "GND", "severity": "error", "type": "unconnected_items",
                                                         "count": 1}])
            self.assertEqual(build._violations(rep)[-1], ("error", "unconnected_items", "unconnected", ("net GND",)))
            self.assertEqual([v for v in rep["violations"] if v["type"] == "assertion_failure"],
                             [{"type": "assertion_failure", "severity": "warning", "items": [], "count": 2,
                               "description": "Assertion failure (rule 'R')"}])
            self.assertEqual(os.path.getsize(os.path.join(tmp, "p0.pdf")), len(b"%PDF-1.5\n/CreationDate (D:2026:10:27:07:17:42)\n"))


class ProjectPaths(unittest.TestCase):
    def test_the_copy_names_the_project_folder_and_the_libs_release(self):
        """D-LIBS-PIN: the copied tables and project resolve ${ODAP_LIBS_DIR} (here ODAP_LIBS_DIR alone, no pin)."""
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        saved = os.environ.get("ODAP_LIBS_DIR")
        self.addCleanup(lambda: os.environ.__setitem__("ODAP_LIBS_DIR", saved) if saved is not None
                        else os.environ.pop("ODAP_LIBS_DIR", None))
        os.environ["ODAP_LIBS_DIR"] = "/libs"
        table = '(lib (name "a")(type "KiCad")(uri "${ODAP_LIBS_DIR}/kicad/symbols/a.kicad_sym"))\n' \
                '(lib (name "b")(type "KiCad")(uri "${KIPRJMOD}/../lib/b.kicad_sym"))\n'
        got = kicad.project_paths("sym-lib-table", table, tmp)
        self.assertIn('"/libs/kicad/symbols/a.kicad_sym"', got)
        self.assertIn('"%s/../lib/b.kicad_sym"' % tmp, got)
        self.assertEqual(kicad.project_paths("x.kicad_sch", table, tmp), table)


if __name__ == "__main__":
    unittest.main()
