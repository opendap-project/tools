"""odw pcb readiness on a synthetic libs checkout, board and fab package, written into a temporary folder."""
import csv
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.path.join(HERE, "..")
sys.path.insert(0, ENGINE)

import checks  # noqa: E402
import kicadfp  # noqa: E402
import libsidx  # noqa: E402
from libsidx import Libs  # noqa: E402
from package import Package  # noqa: E402

QFN = '''(footprint "QFN-4"
  (fp_rect (start -1 -1) (end 1 1) (layer "F.Fab"))
  (pad "1" smd rect (at -0.6 -0.6) (size 0.3 0.3) (layers "F.Cu"))
  (pad "2" smd rect (at -0.6 0.6) (size 0.3 0.3) (layers "F.Cu"))
  (pad "3" smd rect (at 0.6 0.6) (size 0.3 0.3) (layers "F.Cu"))
  (pad "4" smd rect (at 0.6 -0.6) (size 0.3 0.3) (layers "F.Cu"))
)'''
# pin 1 bottom left, anchor 0.5 mm right of the body centre
SOT = '''(footprint "SOT-3"
  (fp_line (start -1.5 -0.7) (end 0.5 0.7) (layer "F.Fab"))
  (pad "1" smd rect (at -1.45 0.65) (size 0.5 0.4) (layers "F.Cu"))
  (pad "2" smd rect (at -1.45 -0.65) (size 0.5 0.4) (layers "F.Cu"))
  (pad "3" smd rect (at 0.45 0) (size 0.5 0.4) (layers "F.Cu"))
)'''
R0402 = '''(footprint "R_0402"
  (fp_rect (start -0.5 -0.25) (end 0.5 0.25) (layer "F.Fab"))
  (pad "1" smd rect (at -0.5 0) (size 0.5 0.5) (layers "F.Cu"))
  (pad "2" smd rect (at 0.5 0) (size 0.5 0.5) (layers "F.Cu"))
)'''
XTAL = R0402.replace("R_0402", "XTAL").replace('(at -0.5 0)', '(at 9 0)').replace('(at 0.5 0)', '(at -0.5 0)').replace('(at 9 0)', '(at 0.5 0)')

PART = '''[part]
mpn = "{mpn}"
manufacturer = "Acme"
datasheet_rev = "A"
lifecycle = {{ status = "{status}", source = "Acme page", read = "2026-12-31" }}
second_sources = []
[footprint]
name = "{fp}"
land_pattern = "{lp}"
land_pattern_cite = "DS A p. 9, Figure 3"
[[footprint.pads]]
number = "1"
cite = "{padcite}"
'''


def fp_block(ref, lib, name, x, y, rot=0, side="F.Cu", mpn="", mfr="Acme", value="V", attr="smd", model=None, ds=""):
    m = f'(model "{model}")' if model else ""
    return (f'(footprint "{lib}:{name}" (layer "{side}") (at {x} {y} {rot})\n'
            f'  (property "Reference" "{ref}") (property "Value" "{value}") (property "Datasheet" "{ds}")\n'
            f'  (property "MPN" "{mpn}") (property "Manufacturer" "{mfr}") (attr {attr}) {m})\n')


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


class Fixture:
    def __init__(self, root):
        self.root = root
        libs = self.libs = os.path.join(root, "libs")
        gen = os.path.join(libs, "kicad", "generator")
        write(os.path.join(libs, "parts", "manifest.toml"), '''schema = "opendap.part/v1"
[[file]]
id = "acme/u1/datasheet"
mpn = "U1-ACTIVE"
manufacturer = "Acme"
kind = "datasheet"
url = "https://acme.example/u1.pdf"
revision = "A"
sha256 = "00"
[[file]]
id = "acme/q1/datasheet"
mpn = "Q1-OLD"
manufacturer = "Acme"
kind = "datasheet"
url = "https://acme.example/q1.pdf"
''')
        write(os.path.join(gen, "parts", "acme", "U1-ACTIVE.toml"),
              PART.format(mpn="U1-ACTIVE", status="Active", fp="QFN-4", lp="manufacturer", padcite="p. 9"))
        write(os.path.join(gen, "parts", "acme", "pins", "U1-ACTIVE.toml"), '[part]\nmpn = "NOT-A-PART"\n')
        write(os.path.join(gen, "parts", "acme", "Q1-OLD.toml"),
              PART.format(mpn="Q1-OLD", status="Obsolete", fp="SOT-3", lp="ipc7351b", padcite="p. 9"))
        write(os.path.join(gen, "parts", "acme", "U2-QUIET.toml"),
              PART.format(mpn="U2-QUIET", status="Not stated", fp="QFN-4B", lp="manufacturer",
                          padcite="copper size UNVERIFIED (OpenDAP choice)"))
        write(os.path.join(gen, "records", "acme", "Y1.toml"), '[part]\nmpn = "Y1"\nmanufacturer = "Acme"\n'
              'lifecycle = { status = "Active", source = "Acme page", read = "2026-12-31" }\nsecond_sources = []\n')
        fpd = os.path.join(libs, "kicad", "footprints", "acme.pretty")
        for name, text in (("QFN-4", QFN), ("QFN-4B", QFN), ("SOT-3", SOT)):
            write(os.path.join(fpd, name + ".kicad_mod"), text)
        write(os.path.join(libs, "kicad", "3dmodels", "acme.3dshapes", "QFN-4.step"), "x")
        board = self.board_dir = os.path.join(root, "board")
        write(os.path.join(board, "lib", "R_0402.kicad_mod"), R0402)
        write(os.path.join(board, "lib", "XTAL.kicad_mod"), XTAL)
        write(os.path.join(board, "fp-lib-table"), '(fp_lib_table (version 7)\n'
              ' (lib (name "acme")(type "KiCad")(uri "${ODAP_LIBS_DIR}/kicad/footprints/acme.pretty"))\n'
              ' (lib (name "Proj")(type "KiCad")(uri "${KIPRJMOD}/lib")))\n')
        mdl = "${OPENDAP_KICAD_3DMODELS}/acme.3dshapes/QFN-4.step"
        fps = [fp_block("U1", "acme", "QFN-4", 10, 20, 90, mpn="U1-ACTIVE", model=mdl),
               fp_block("U2", "acme", "QFN-4", 12, 20, mpn="U1-ACTIVE", model=mdl),
               fp_block("U3", "acme", "QFN-4B", 14, 20, mpn="U2-QUIET", model=mdl),
               fp_block("Q1", "acme", "SOT-3", 16, 20, 0, side="B.Cu", mpn="Q1-OLD", model=mdl),
               fp_block("R1", "Proj", "R_0402", 18, 20, mpn="RC0402", value="10k", model=mdl, ds="https://r.example"),
               fp_block("R2", "Proj", "R_0402", 19, 20, mpn="", value="1k", model="${OPENDAP_KICAD_3DMODELS}/none.step"),
               fp_block("Y1", "Proj", "XTAL", 20, 20, mpn="Y1"),
               fp_block("R9", "Proj", "R_0402", 21, 20, mpn="RC0402", value="10k", attr="smd dnp", model=mdl),
               fp_block("FID1", "Proj", "R_0402", 22, 20, attr="exclude_from_pos_files exclude_from_bom")]
        self.board = os.path.join(board, "b.kicad_pcb")
        write(self.board, "(kicad_pcb (version 20240108)\n" + "".join(fps) + ")\n")
        write(os.path.join(board, "lands.toml"), '''schema = "opendap.land-checks/v1"
[[land]]
footprint = "Proj:R_0402"
mpns = ["RC0402"]
status = "verified"
source = "Acme RC p. 3, Figure 2"
[[land]]
footprint = "acme:SOT-3"
mpns = ["Q1-*"]
status = "deviates"
source = "Acme Q p. 4"
reason = "pads 0.2 mm longer"
[[land]]
footprint = "XTAL"
status = "unverified"
source = "Acme Y p. 2"
reason = "the drawing gives no pad length"
''')
        self.package = os.path.join(root, "fab")
        write(os.path.join(self.package, "b-pos.csv"), "Ref,Val,Package,PosX,PosY,Rot,Side\n"
              '"U1","V","QFN-4",10.000000,-20.000000,90.000000,top\n'
              '"U2","V","QFN-4",12.000000,-20.000000,0.000000,top\n'
              '"U3","V","QFN-4B",14.000000,-20.000000,0.000000,top\n'
              '"Q1","V","SOT-3",16.000000,-20.000000,0.000000,bottom\n'
              '"R1","10k","R_0402",18.000000,-20.000000,0.000000,top\n'
              '"R2","1k","R_0402",19.500000,-20.000000,0.000000,top\n'
              '"Y1","V","XTAL",20.000000,-20.000000,0.000000,top\n'
              '"X9","V","XTAL",1.000000,-1.000000,0.000000,top\n')
        write(os.path.join(self.package, "b-bom.csv"),
              '"Designator","Quantity","Value","Package","Manufacturer","Manufacturer Part Number","Distributor Part Number"\n'
              '"U1,U2","2","V","acme:QFN-4","Acme","U1-ACTIVE",""\n'
              '"U3","1","V","acme:QFN-4B","Acme","U2-QUIET",""\n'
              '"Q1","1","V","acme:SOT-3","Acme","Q1-NEW",""\n'
              '"R1","1","10k","Proj:R_0402","Acme","RC0402",""\n'
              '"Y1","1","V","Proj:XTAL","Acme","Y1",""\n')


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.fx = Fixture(cls.tmp.name)
        sys.path.insert(0, ENGINE)
        import readiness
        cls.r = readiness

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def matrix(self, **kw):
        fx = self.fx
        lands = kw.get("lands", [])
        ctx = self.r.Context(fx.board, fx.libs, lands, kw.get("package"), False)
        return self.r.study(ctx, self.r.bom_lines(kicadfp.board_footprints(fx.board), kw.get("line_map", {})))

    def cell(self, m, mpn_or_value, check):
        opt = next(o for o in m["options"] if (o["mpn"] or o["value"]) == mpn_or_value)
        return next((r["state"], r["why"]) for r in m["results"] if r["option"] == opt["id"] and r["criterion"] == check)


class Lines(Base):
    def test_groups_as_the_fab_bom_and_drops_parts_out_of_it(self):
        m = self.matrix()
        refs = sorted(" ".join(o["refs"]) for o in m["options"])
        self.assertEqual(refs, ["Q1", "R1", "R2", "U1 U2", "U3", "Y1"])  # R9 dnp, FID1 out of the BOM

    def test_line_map_labels_and_orders(self):
        m = self.matrix(line_map={"U2-QUIET": 3, "Y1": 1})
        self.assertEqual([o["line"] for o in m["options"]][:2], [1, 3])
        self.assertTrue(m["options"][0]["name"].startswith("L1 Y1"))


class Checks(Base):
    def test_mpn(self):
        m = self.matrix()
        self.assertEqual(self.cell(m, "U1-ACTIVE", "mpn")[0], "pass")
        self.assertEqual(self.cell(m, "1k", "mpn")[0], "fail")

    def test_lifecycle(self):
        m = self.matrix()
        self.assertEqual(self.cell(m, "U1-ACTIVE", "lifecycle")[0], "pass")
        self.assertEqual(self.cell(m, "Q1-OLD", "lifecycle")[0], "fail")
        self.assertEqual(self.cell(m, "U2-QUIET", "lifecycle")[0], "unverified")
        self.assertEqual(self.cell(m, "RC0402", "lifecycle")[0], "warning")  # generic R_ by value
        self.assertEqual(self.cell(m, "Y1", "lifecycle")[0], "pass")          # from records/

    def test_lifecycle_by_orderable_code_exactly(self):
        with tempfile.TemporaryDirectory() as root:
            d = os.path.join(root, "kicad", "generator", "records", "acme")
            os.makedirs(d)
            with open(os.path.join(d, "X1.toml"), "w") as fh:
                fh.write('[part]\nmpn = "X1"\nmanufacturer = "Acme"\norderable = ["X1 32.768kHz 7pF"]\n'
                         'lifecycle = { status = "Active", source = "Acme page", read = "2026-12-31" }\nsecond_sources = []\n')
            idx = libsidx.Libs(root)
            self.assertIn(libsidx.key("X1"), idx.lifecycle)
            self.assertIn(libsidx.key("X1 32.768kHz 7pF"), idx.lifecycle)
            self.assertNotIn(libsidx.key("X1 32.768kHz 12.5pF"), idx.lifecycle)   # no prefix match

    def test_datasheet_by_orderable_code(self):
        """A BOM that names the ordered code (the part record's orderable) finds the base MPN's datasheet."""
        with tempfile.TemporaryDirectory() as root:
            write(os.path.join(root, "parts", "manifest.toml"), 'schema = "opendap.part/v1"\n[[file]]\n'
                  'id = "acme/x1/datasheet"\nmpn = "X1"\nmanufacturer = "Acme"\nkind = "datasheet"\n'
                  'url = "https://acme.example/x1.pdf"\nrevision = "A"\nsha256 = "11"\n')
            write(os.path.join(root, "kicad", "generator", "records", "acme", "X1.toml"),
                  '[part]\nmpn = "X1"\nmanufacturer = "Acme"\norderable = ["X1(55)"]\n'
                  'lifecycle = { status = "Active", source = "Acme page", read = "2026-12-31" }\nsecond_sources = []\n')
            libs = Libs(root)
            line = {"mpn": "X1(55)", "parts": [{"manufacturer": "Acme", "datasheet": "~"}]}
            state, why = checks.datasheet(line, libs)
            self.assertEqual(state, "pass", why)
            self.assertIn("acme/x1/datasheet", why)
            other = dict(line, mpn="X1(99)")                                  # not an orderable code of the record
            self.assertEqual(checks.datasheet(other, libs)[0], "fail")

    def series_libs(self, root, codes='["RC04*"]', mfr="Acme", status="Active"):
        """A libs checkout with one series record (kicad/generator/series/) and its datasheet in the manifest."""
        write(os.path.join(root, "parts", "manifest.toml"), '''schema = "opendap.part/v1"
[[file]]
id = "acme/rc-series/datasheet"
mpn = "RC series"
manufacturer = "Acme"
kind = "datasheet"
url = "https://acme.example/rc.pdf"
revision = "B"
sha256 = "11"
''')
        write(os.path.join(root, "kicad", "generator", "series", "acme", "RC.toml"),
              f'[series]\nname = "RC"\nmanufacturer = "{mfr}"\ncodes = {codes}\ndatasheet = "acme/rc-series/datasheet"\n'
              f'lifecycle = {{ status = "{status}", source = "Acme series page", read = "2026-12-31" }}\n')
        return Libs(root)

    def test_series_gives_lifecycle_and_datasheet_by_code_prefix(self):
        with tempfile.TemporaryDirectory() as root:
            libs = self.series_libs(root)
            line = {"mpn": "RC0402FR-0710KL", "fp": "Proj:R_0402", "parts": [{"manufacturer": "Acme", "datasheet": ""}]}
            state, why = checks.lifecycle(line, libs)
            self.assertEqual(state, "pass")
            self.assertIn("series RC (RC04*)", why)
            state, why = checks.datasheet(line, libs)
            self.assertEqual(state, "pass")
            self.assertIn("acme/rc-series/datasheet (B)", why)

    def test_series_needs_the_same_manufacturer_and_the_prefix(self):
        with tempfile.TemporaryDirectory() as root:
            libs = self.series_libs(root)
            other = {"mpn": "RC0402FR-0710KL", "fp": "Proj:R_0402", "parts": [{"manufacturer": "Other", "datasheet": ""}]}
            self.assertEqual(checks.lifecycle(other, libs)[0], "fail")      # not generic, no record
            miss = {"mpn": "RC0603FR-0710KL", "fp": "Proj:R_0603", "parts": [{"manufacturer": "Acme", "datasheet": ""}]}
            self.assertIsNone(libs.series_of(miss))

    def test_an_exact_record_wins_over_its_series(self):
        with tempfile.TemporaryDirectory() as root:
            self.series_libs(root, status="Discontinued")
            write(os.path.join(root, "kicad", "generator", "records", "acme", "RC0402X.toml"),
                  '[part]\nmpn = "RC0402X"\nmanufacturer = "Acme"\n'
                  'lifecycle = { status = "Active", source = "Acme page", read = "2026-12-31" }\nsecond_sources = []\n')
            libs = Libs(root)
            line = {"mpn": "RC0402X", "fp": "Proj:R_0402", "parts": [{"manufacturer": "Acme", "datasheet": ""}]}
            self.assertEqual(checks.lifecycle(line, libs)[0], "pass")

    def test_series_without_a_stated_lifecycle_is_unverified(self):
        with tempfile.TemporaryDirectory() as root:
            libs = self.series_libs(root, status="Not stated")
            line = {"mpn": "RC0402FR-0710KL", "fp": "Proj:R_0402", "parts": [{"manufacturer": "Acme", "datasheet": ""}]}
            self.assertEqual(checks.lifecycle(line, libs)[0], "unverified")

    def test_lifecycle_words_match_exactly(self):
        libs = Libs(self.fx.libs)
        line = {"mpn": "U1-ACTIVE", "fp": "QFN-4", "parts": []}
        for status, state in (("Active", "pass"), ("Inactive", "fail"), ("Not active", "fail"), ("Active, Production", "pass"),
                              ("Active soon", "unverified"), ("Preview", "unverified")):
            libs.lifecycle["U1-ACTIVE"]["lifecycle"] = {"status": status}
            self.assertEqual(checks.lifecycle(line, libs)[0], state, status)

    def test_option_ids_are_unique(self):
        m = self.matrix()
        self.assertEqual(len({o["id"] for o in m["options"]}), len(m["options"]))

    def test_the_pin_table_is_not_a_part(self):
        self.assertNotIn("NOT-A-PART", Libs(self.fx.libs).lifecycle)

    def test_datasheet(self):
        m = self.matrix()
        self.assertEqual(self.cell(m, "U1-ACTIVE", "datasheet")[0], "pass")
        self.assertEqual(self.cell(m, "Q1-OLD", "datasheet")[0], "warning")    # no sha256
        state, why = self.cell(m, "RC0402", "datasheet")
        self.assertEqual(state, "warning")
        self.assertIn("https://r.example", why)
        self.assertEqual(self.cell(m, "U2-QUIET", "datasheet")[0], "fail")

    def test_datasheet_cache(self):
        line = {"mpn": "U1-ACTIVE", "parts": []}
        libs = Libs(self.fx.libs)
        self.assertEqual(checks.datasheet(line, libs, lambda f: "cached")[0], "pass")
        self.assertEqual(checks.datasheet(line, libs, lambda f: "missing")[0], "warning")

    def test_land(self):
        lands = self.r._toml(os.path.join(self.fx.board_dir, "lands.toml"), self.r.LANDS_SCHEMA, "x")["land"]
        m = self.matrix(lands=lands)
        self.assertEqual(self.cell(m, "U1-ACTIVE", "land")[0], "pass")
        state, why = self.cell(m, "U2-QUIET", "land")
        self.assertEqual(state, "unverified")
        self.assertIn("footprint.pads[0].cite", why)
        self.assertEqual(self.cell(m, "Q1-OLD", "land")[0], "warning")         # ipc7351b in libs wins over a check
        self.assertEqual(self.cell(m, "RC0402", "land"), ("pass", "checked: Acme RC p. 3, Figure 2"))
        self.assertEqual(self.cell(m, "1k", "land")[0], "unverified")           # no MPN: the check names one
        self.assertIn("no pad length", self.cell(m, "Y1", "land")[1])

    def test_land_check_statuses_and_patterns(self):
        line = {"lib_in_libs": False, "fpid": "acme:SOT-3", "fp": "SOT-3", "mpn": "Q1-OLD"}
        lands = [{"footprint": "acme:SOT-3", "mpns": ["Q1-*"], "status": "deviates", "source": "S", "reason": "R"}]
        self.assertEqual(checks.land(line, None, lands), ("warning", "S: R"))
        self.assertEqual(checks.land(dict(line, mpn="Q2"), None, lands)[0], "unverified")

    def test_model(self):
        m = self.matrix()
        self.assertEqual(self.cell(m, "U1-ACTIVE", "model")[0], "pass")
        self.assertIn("not found", self.cell(m, "1k", "model")[1])
        self.assertIn("no 3D model", self.cell(m, "Y1", "model")[1])

    def test_cpl(self):
        m = self.matrix()
        self.assertEqual(self.cell(m, "U1-ACTIVE", "cpl")[0], "pass")
        state, why = self.cell(m, "Q1-OLD", "cpl")
        self.assertEqual(state, "warning")
        self.assertIn("0.500 mm from the body centre", why)
        self.assertIn("270° off", why)
        self.assertIn("180° off", self.cell(m, "Y1", "cpl")[1])

    def test_zero_orientation(self):
        geo = kicadfp.footprint_geometry(QFN)
        self.assertEqual(checks.zero_orientation(geo)[0], 0)
        top_centre = {"pads": [{"number": "1", "type": "smd", "x": 0, "y": -1}, {"number": "2", "type": "smd", "x": 0, "y": 1},
                               {"number": "3", "type": "smd", "x": 1, "y": 0}], "body": [-1, -1, 1, 1]}
        self.assertEqual(checks.zero_orientation(top_centre)[0], 0)
        centre = dict(top_centre, pads=[dict(top_centre["pads"][0], y=0)] + top_centre["pads"][1:])
        self.assertIsNone(checks.zero_orientation(centre)[0])


class PackageChecks(Base):
    def test_package(self):
        m = self.matrix(package=Package(self.fx.package))
        self.assertEqual(self.cell(m, "U1-ACTIVE", "pos")[0], "pass")
        self.assertEqual(self.cell(m, "U1-ACTIVE", "bom")[0], "pass")
        self.assertEqual(self.cell(m, "RC0402", "pos")[0], "pass")
        self.assertIn("R2 at (19.500000", self.cell(m, "1k", "pos")[1])
        self.assertIn("not in the BOM: R2", self.cell(m, "1k", "bom")[1])
        self.assertIn("Q1-NEW", self.cell(m, "Q1-OLD", "bom")[1])

    def test_a_reference_listed_twice_fails(self):
        d = os.path.join(self.tmp.name, "twice")
        os.makedirs(d, exist_ok=True)
        for f in ("b-pos.csv", "b-bom.csv"):
            text = read(os.path.join(self.fx.package, f))
            if f == "b-bom.csv":
                text += '"U1","1","V","acme:QFN-4","Acme","U1-ACTIVE",""\n'
            else:
                text += '"U1","V","QFN-4",10.000000,-20.000000,90.000000,top\n'
            write(os.path.join(d, f), text)
        m = self.matrix(package=Package(d))
        self.assertIn("more than once", self.cell(m, "U1-ACTIVE", "pos")[1])
        self.assertIn("more than once", self.cell(m, "U1-ACTIVE", "bom")[1])

    def test_bom_row_compares_every_column(self):
        d = os.path.join(self.tmp.name, "maker")
        text = read(os.path.join(self.fx.package, "b-bom.csv")).replace('"U3","1","V","acme:QFN-4B","Acme"', '"U3","1","V","acme:QFN-4B","Other"')
        write(os.path.join(d, "b-bom.csv"), text)
        m = self.matrix(package=Package(d))
        self.assertIn("Manufacturer 'Other'", self.cell(m, "U2-QUIET", "bom")[1])

    def test_designator_ranges(self):
        from package import designators
        self.assertEqual(designators("C501,C804-C806,NT1201"), ["C501", "C804", "C805", "C806", "NT1201"])
        self.assertEqual(designators("TP1-X3"), ["TP1-X3"])

    def test_extra_references(self):
        p = Package(self.fx.package)
        self.assertEqual(p.extra({"U1"}, {"U1", "U2"}), (["Q1", "R1", "R2", "U2", "U3", "X9", "Y1"], ["Q1", "R1", "U3", "Y1"]))


class Render(Base):
    def test_urls_become_autolinks_and_lines_lose_trailing_spaces(self):
        m = self.matrix()
        m["results"][0]["why"] = "see https://example.com/ds.pdf, p. 3 and <https://example.com/kept> or www.example.com/doc?31  "
        md = self.r.render(m, None)
        self.assertIn("<https://example.com/ds.pdf>, p. 3", md)
        self.assertIn("<https://example.com/kept>", md)
        self.assertIn("`www.example.com/doc?31`", md)
        self.assertNotIn("<<", md)
        self.assertFalse(any(line != line.rstrip() for line in md.split("\n")))


class CommandLine(Base):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, os.path.join(ENGINE, "readiness.py"), *args], capture_output=True, text=True,
                              env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")})

    def test_writes_the_matrix_and_fails_on_a_failing_line(self):
        out = os.path.join(self.tmp.name, "out")
        r = self.run_cli(self.fx.board, "--libs", self.fx.libs, "--lands", os.path.join(self.fx.board_dir, "lands.toml"),
                         "--package", self.fx.package, "--out", out)
        self.assertEqual(r.returncode, 1, r.stderr)
        m = json.loads(read(os.path.join(out, "b-readiness.json")))
        self.assertEqual(m["schema"], "opendap.matrix/v1")
        self.assertEqual(m["package_extra"]["pos"], ["X9"])
        rows = list(csv.DictReader(io.StringIO(read(os.path.join(out, "b-readiness.csv")))))
        self.assertEqual(len(rows), 6 * 8)
        self.assertIn("## Summary", read(os.path.join(out, "b-readiness.md")))

    def test_house_and_facts_add_the_assembly_checks(self):
        house = os.path.join(self.tmp.name, "house.toml")
        facts = os.path.join(self.tmp.name, "facts.toml")
        with open(house, "w", encoding="utf-8") as fh:
            fh.write('schema = "opendap.assembly-house/v1"\nname = "Fab"\nprocesses = ["smt"]\nchip_min_mm = [0.4, 0.2]\n'
                     'fine_pitch_min_mm = 0.3\nbga_pitch_min_mm = 0.4\naccepts = ["reel"]\nfeeders = ["reel"]\n'
                     'reflow_peak_min_c = 235\n[second_side]\nmax_mg_per_mm2 = 46.5\n')
        with open(facts, "w", encoding="utf-8") as fh:
            fh.write('schema = "opendap.assembly-facts/v1"\n[[part]]\nmpns = ["RC0402"]\nprocess = "reflow"\n'
                     'packaging = ["reel"]\nmsl = "1"\nreflow_peak_c = 260\nreflow_cycles = 3\nsource = "DS"\n')
        r = self.run_cli(self.fx.board, "--libs", self.fx.libs, "--house", house, "--facts", facts, "--json")
        m = json.loads(r.stdout)
        crit = [c["id"] for c in m["criteria"]]
        self.assertEqual(crit[-6:], ["placeable", "process", "packaging", "msl", "reflow", "second_side"])
        opt = next(o for o in m["options"] if o["mpn"] == "RC0402")
        cells = {x["criterion"]: x["state"] for x in m["results"] if x["option"] == opt["id"]}
        self.assertEqual((cells["process"], cells["packaging"], cells["msl"], cells["reflow"]), ("pass",) * 4)
        r = self.run_cli(self.fx.board, "--libs", self.fx.libs, "--facts", facts, "--json")
        self.assertEqual(r.returncode, 2)

    def test_no_libs_is_a_usage_error(self):
        r = self.run_cli(self.fx.board, "--libs", os.path.join(self.tmp.name, "nope"), "--json")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(json.loads(r.stdout)["error"]["code"], "libs.not_found")


class Envelopes(unittest.TestCase):
    def test_board_facts_give_each_part_s_box_and_height(self):
        import readiness
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "facts.json")
            with open(f, "w") as fh:
                json.dump({"schema": "opendap.board-facts/v1", "parts": [
                    {"ref": "U1", "box": [0, 0, 7, 7], "height": 0.9, "side": "front"},
                    {"ref": "H1", "box": [0, 0, 1, 1], "height": None, "side": "front"}]}, fh)
            env = readiness.load_envelopes(f)
            self.assertEqual(env, {"U1": {"box": [0, 0, 7, 7], "height": 0.9, "side": "front"}})
            with open(f, "w") as fh:
                json.dump({"schema": "other/v1", "parts": []}, fh)
            with self.assertRaises(Exception):
                readiness.load_envelopes(f)


if __name__ == "__main__":
    unittest.main()
