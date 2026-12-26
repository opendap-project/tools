"""odw variant: part resolution in both modes, the absent-state classes and findings, and the software outputs, on
synthetic parts and nets (no KiCad).
"""
import os
import tempfile
import unittest

import varianttest  # noqa: F401  (the paths: electronics/variant on sys.path; GIT_* dropped)
from varianttest import FIX, BOARD, VARIANTS, read, codes
import absent  # noqa: E402
import catalog  # noqa: E402
import kicad  # noqa: E402
import resolve  # noqa: E402
import software  # noqa: E402
import variantfile  # noqa: E402


def comp(ref, block, value="1k", dnp=False, fields=None, variants=None, footprint="R_0603"):
    return {"ref": ref, "value": value, "footprint": footprint, "fields": {"Block": block, **(fields or {})},
            "dnp": dnp, "in_bom": True, "sheetfile": "", "sheet": "/", "variants": variants or {}}


class Resolution(unittest.TestCase):
    """Part states from the variant file, the Alt.* field sets and KiCad's own variant data."""

    def setUp(self):
        self.cat = catalog.load(os.path.join(BOARD, "blocks"))
        self.vb = variantfile.load(os.path.join(VARIANTS, "variant-b.toml"))

    def rows(self, comps, v=None):
        rows, found, mode = resolve.components(v or self.vb, self.cat, comps)
        return {r["ref"]: r for r in rows}, found, mode

    def test_generated_mode(self):
        rows, found, mode = self.rows([
            comp("R1", "blk.core"), comp("R2", "blk.sensor"),
            comp("R3", "blk.sensor", fields={"Alt.zero-ohm.Value": "0R"}),
            comp("R4", "blk.mem", "MEM-32", fields={"Alt.mem-16.Value": "MEM-16", "Alt.mem-16.MPN": "M16"}),
            comp("R5", "blk.mem", dnp=True, fields={"Alt.mem-16.DNP": "no"}),
            comp("R6", "blk.core", fields={"Alt.zero-ohm.Value": "0R"})])
        self.assertEqual(mode, "generated")
        self.assertEqual(codes(found), [])
        self.assertFalse(rows["R1"]["dnp"])
        self.assertTrue(rows["R2"]["dnp"] and rows["R3"]["dnp"])
        self.assertEqual((rows["R4"]["value"], rows["R4"]["mpn"]), ("MEM-16", "M16"))
        self.assertFalse(rows["R5"]["dnp"])
        self.assertEqual(rows["R6"]["value"], "0R")              # instrumentation links follow the variant

    def test_full_keeps_the_base_design(self):
        full = variantfile.load(os.path.join(VARIANTS, "full.toml"))
        rows, found, _ = self.rows([comp("R4", "blk.mem", "MEM-32", fields={"Alt.mem-16.Value": "MEM-16"}),
                                    comp("R5", "blk.mem", dnp=True, fields={"Alt.mem-16.DNP": "no"}),
                                    comp("R6", "blk.core", fields={"Alt.zero-ohm.Value": "0R"})], full)
        self.assertEqual((rows["R4"]["value"], rows["R5"]["dnp"], rows["R6"]["value"]), ("MEM-32", True, "1k"))

    def test_kicad_mode_mismatches(self):
        kd = lambda dnp=None, **f: {"variant-b": {"dnp": dnp, "in_bom": None, "fields": f}}  # noqa: E731
        rows, found, mode = self.rows([
            comp("R1", "blk.core", variants=kd(dnp=True)),                   # DNP flip in a fit block
            comp("R2", "blk.sensor", variants=kd(Value="x")),                # dnp block that KiCad fits
            comp("R3", "blk.mem", "MEM-32", fields={"Alt.mem-16.Value": "MEM-16"}, variants=kd(Value="MEM-8"))])
        self.assertEqual(mode, "kicad")
        self.assertEqual(codes(found, "error"), ["kicad.dnp-mismatch", "kicad.field-mismatch"])
        self.assertFalse(rows["R1"]["dnp"])       # the variant file wins
        self.assertTrue(rows["R2"]["dnp"])

    def test_kicad_mode_dnp_block_already_dnp_in_the_base(self):
        # KiCad's netlist leaves out a variant entry equal to the base design: a part already DNP in the
        # base needs none in a variant that does not fit its block
        kd = {"variant-b": {"dnp": None, "in_bom": None, "fields": {"Value": "x"}}}
        rows, found, mode = self.rows([comp("R1", "blk.core", variants=kd),
                                       comp("R2", "blk.sensor", dnp=True)])
        self.assertEqual(mode, "kicad")
        self.assertNotIn("kicad.dnp-mismatch", codes(found, "error"))
        self.assertTrue(rows["R2"]["dnp"])

    def test_alternate_without_data_and_footprint_swap(self):
        _, found, _ = self.rows([comp("R1", "blk.core"), comp("R4", "blk.mem")])
        self.assertIn("alternate.no-data", codes(found, "error"))
        _, found, _ = self.rows([comp("R4", "blk.mem", fields={"Alt.mem-16.Footprint": "R_0402"})])
        self.assertIn("alternate.footprint", codes(found, "error"))

    def test_schematic_block_names(self):
        _, found, _ = self.rows([comp("R1", "blk.core-ldo"), comp("R2", "blk.nope"), comp("R3", ""),
                                 comp("R4", "blk.mem", fields={"Alt.mem-16.Value": "x"})])
        self.assertEqual(codes(found, "warning"), ["sch.block-empty", "sch.block-field-missing",
                                                   "sch.block-undeclared"])
        self.assertEqual(codes(found, "error"), ["sch.block-unknown"])

    def test_bom_and_diffs(self):
        comps = [comp("R1", "blk.core"), comp("R2", "blk.core"), comp("R3", "blk.sensor"),
                 comp("R4", "blk.mem", "MEM-32", fields={"Alt.mem-16.Value": "MEM-16"})]
        full = variantfile.load(os.path.join(VARIANTS, "full.toml"))
        ra, _, _ = resolve.components(full, self.cat, comps)
        rb, _, _ = resolve.components(self.vb, self.cat, comps)
        lines = resolve.bom(rb)
        self.assertEqual([(ln["refs"], ln["dnp"]) for ln in lines],
                         [(["R1", "R2"], False), (["R4"], False), (["R3"], True)])
        self.assertEqual([d["block"] for d in resolve.diff_blocks(full, self.vb, self.cat)], ["blk.mem", "blk.sensor"])
        self.assertEqual([d["ref"] for d in resolve.diff_parts(ra, rb)], ["R3", "R4"])
        self.assertEqual(resolve.diff_lines(resolve.bom(ra), lines),
                         [{"part": "1k", "footprint": "R_0603", "quantity": [3, 2]},
                          {"part": "MEM-16", "footprint": "R_0603", "quantity": [0, 1]},
                          {"part": "MEM-32", "footprint": "R_0603", "quantity": [1, 0]}])


def nd(ref, pin, pintype="passive"):
    return {"ref": ref, "pin": pin, "pintype": pintype}


class AbsentState(unittest.TestCase):
    """The absent-state check (spec §6) on synthetic parts and nets over the fixture's block records."""

    def setUp(self):
        self.cat = catalog.load(os.path.join(BOARD, "blocks"))
        self.vb = variantfile.load(os.path.join(VARIANTS, "variant-b.toml"))
        self.full = variantfile.load(os.path.join(VARIANTS, "full.toml"))
        sens = {"sheetfile": "sensor.kicad_sch"}
        self.comps = [comp("U1", "blk.core"), comp("R1", "blk.core"), {**comp("S1", "blk.sensor"), **sens},
                      {**comp("R2", "blk.sensor"), **sens}, comp("M1", "blk.mem"), comp("M3", "blk.mem", dnp=True)]
        self.nets = [
            {"name": "VDD", "nodes": [nd("R1", "1"), nd("U1", "V", "power_in"), nd("S1", "V", "power_in"),
                                      nd("M1", "V", "power_in")]},
            {"name": "GND", "nodes": [nd("U1", "G", "power_in"), nd("S1", "G", "power_in")]},
            {"name": "/SINT", "nodes": [nd("U1", "A", "input"), nd("S1", "INT", "output")]},
            {"name": "/SEN", "nodes": [nd("U1", "B", "output"), nd("S1", "EN", "input")]},
            {"name": "/SDA", "nodes": [nd("U1", "C", "bidirectional"), nd("R1", "2"), nd("S1", "SDA", "bidirectional"),
                                       nd("M1", "SDA", "bidirectional")]},
            {"name": "/SCL", "nodes": [nd("U1", "D", "bidirectional"), nd("M1", "SCL", "bidirectional"),
                                       nd("S1", "SCL", "bidirectional")]},
            {"name": "/Sensor/SRST", "nodes": [nd("U1", "E", "input"), nd("M1", "RST", "input"),
                                               nd("S1", "RST", "output")]},
            {"name": "SVOUT", "nodes": [nd("S1", "VOUT", "power_out"), nd("M1", "VIO", "power_in")]},
            {"name": "/Sensor/SX", "nodes": [nd("S1", "X", "output"), nd("R2", "1")]},
            {"name": "/Memory/MOPT", "nodes": [nd("M1", "OPT"), nd("M3", "1")]},
            {"name": "/XOPT", "nodes": [nd("U1", "F", "input"), nd("M3", "2")]},
            {"name": "unconnected-(U1-NC)", "nodes": [nd("U1", "NC", "no_connect")]},
        ]
        self.tables = {"sensor.kicad_sch": [("SINT", "SoC pull-down: no interrupt"),
                                            ("SRST", "Pulled up on blk.core: out of reset")]}

    def check(self, variant=None, tables=None, nets=None):
        v = variant or self.vb
        rows, _, _ = resolve.components(v, self.cat, self.comps)
        return absent.check(v, self.cat, rows, self.comps, nets or self.nets,
                            self.tables if tables is None else tables)

    def test_classes_and_findings(self):
        rep, found = self.check()
        self.assertEqual(rep["schema"], "opendap.variant-absent-state/v1")
        self.assertEqual(rep["dnp_blocks"], ["blk.sensor"])
        by = {n["net"]: n for n in rep["nets"]}
        self.assertEqual({k: (v["class"], v["scope"], v["expected"]) for k, v in by.items()}, {
            "/SINT": ("single-pin", "block", True),         # declared: the SoC's pull holds it
            "/SEN": ("single-pin", "block", False),         # an output left alone: undeclared
            "/SDA": ("defined", "block", False),            # R1 pulls it up, but no state is declared
            "/SCL": ("floating", "block", False),
            "/Sensor/SRST": ("floating", "block", False),   # declared a pull-up that the netlist does not have
            "SVOUT": ("rail-unsourced", "block", False),
            "/Memory/MOPT": ("single-pin", "part", True),   # an option land inside its own block
            "/XOPT": ("single-pin", "part", False),         # an option land leaving another block's input alone
        })
        self.assertEqual(by["/SINT"]["declared"]["kind"], "internal-pull")
        self.assertEqual(by["/SINT"]["declared"]["source"], "sensor.kicad_sch")
        self.assertEqual(by["/SDA"]["remaining"], ["M1", "R1", "U1"])
        self.assertEqual(rep["counts"]["removed"], 1)        # /Sensor/SX: every node in the absent block
        self.assertEqual(rep["counts"]["rails"], 2)          # VDD and GND keep their sources: not listed
        self.assertEqual([(f["level"], f["code"]) for f in found], [
            ("error", "absent.floating"), ("error", "absent.single-pin"), ("warning", "absent.declared-mismatch"),
            ("warning", "absent.rail-unsourced"), ("warning", "absent.single-pin"), ("warning", "absent.undeclared")])
        floating = next(f for f in found if f["code"] == "absent.floating")
        self.assertIn("/SCL", floating["message"])
        self.assertIn("blk.sensor", floating["message"])
        single = next(f for f in found if f["code"] == "absent.single-pin" and f["level"] == "error")
        self.assertIn("/XOPT", single["message"])            # the input U1.F is alone and undriven

    def test_full_variant_only_reports_part_options(self):
        rep, found = self.check(self.full)
        self.assertEqual(rep["dnp_blocks"], [])
        self.assertEqual(sorted(n["net"] for n in rep["nets"]), ["/Memory/MOPT", "/XOPT"])
        self.assertEqual(codes(found), ["absent.single-pin"])

    def test_not_applicable(self):
        _, found = self.check(tables={"sensor.kicad_sch": [("SEN", "Not applicable: never omitted")]})
        self.assertIn("absent.not-applicable", codes(found, "error"))
        md = catalog.load(os.path.join(FIX, "md", "docs", "feature-blocks.md"))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "prod.toml")
            with open(path, "w") as f:
                f.write(read(os.path.join(FIX, "md", "variants", "prod.toml")).replace(
                    '"blk.core" = { state = "fit" }', '"blk.core" = { state = "dnp" }'))
            v = variantfile.load(path)
            rows, _, _ = resolve.components(v, md, [comp("U1", "blk.core"), comp("R1", "blk.sensor")])
            _, found = absent.check(v, md, rows, [comp("U1", "blk.core"), comp("R1", "blk.sensor")],
                                    [{"name": "/A", "nodes": [nd("U1", "1"), nd("R1", "1")]}], {})
            self.assertIn("absent.not-applicable", codes(found, "error"))   # the record says the block stays

    def test_record_declarations_and_name_patterns(self):
        self.cat.blocks["blk.sensor"].absent_nets = [(["SEN", "SDA"], "Tied low on blk.core", "blocks/sensor.toml")]
        rep, found = self.check(tables={})
        by = {n["net"]: n for n in rep["nets"]}
        self.assertTrue(by["/SEN"]["expected"] and by["/SDA"]["expected"])
        self.assertEqual(by["/SEN"]["declared"]["kind"], "tied")
        for cell, yes, no in [("SD_D0-D3", ["SD_D0", "SD_D3"], ["SD_D4", "SD_CLK"]),
                              ("BT_UART_TXD, _RXD, _CTS", ["BT_UART_TXD", "BT_UART_RXD", "BT_UART_CTS"], ["_RXD"]),
                              ("DDR_*_A, DDR_*_B", ["DDR_DQ0_A", "DDR_CK_B"], ["DDR_DQ0_C"]),
                              ("DSD_x, DACx_AOUT_P", ["DSD_L", "DAC1_AOUT_P", "DACR_AOUT_P"], ["DSD_", "DAC1_AOUT_N"]),
                              ("I2C2_SCL (pull-ups on blk.soc)", ["I2C2_SCL"], ["I2C2_SDA"])]:
            pats = absent.patterns(cell)
            for n in yes:
                self.assertTrue(any(p.fullmatch(n) for p in pats), (cell, n))
            for n in no:
                self.assertFalse(any(p.fullmatch(n) for p in pats), (cell, n))

    def test_declared_kinds(self):
        for text, kind in [("Not applicable (never omitted)", "not-applicable"), ("Open: no load", "floating"),
                           ("Left floating by design", "floating"), ("100 kΩ pull-down here: off", "pull"),
                           ("Pulled up on blk.core", "pull"), ("SoC ball pull-down at reset", "internal-pull"),
                           ("0x28; pull-ups on blk.soc-pmuio", "pull"),     # a block ID names where, not who
                           ("Tied to GND", "tied"), ("From blk.radio-power", "described")]:
            self.assertEqual(absent.kind(text), kind, text)

    def test_interface_tables_from_a_sheet(self):
        text = ('(kicad_sch (table (column_count 3) (cells (table_cell "Net" (at 0 0 0)) (table_cell "Direction") '
                '(table_cell "Absent state (block not fitted)") (table_cell "A, B") (table_cell "Input") '
                '(table_cell "Pulled \\"up\\"")))\n(table (column_count 2) (cells (table_cell "Rail") '
                '(table_cell "Voltage") (table_cell "VDD") (table_cell "3.3 V"))))')
        self.assertEqual(kicad.interface_tables(text), [("A, B", 'Pulled "up"')])


class Software(unittest.TestCase):
    """The capabilities and devicetree outputs (spec §7) from the fixture's block records."""

    def setUp(self):
        self.cat = catalog.load(os.path.join(BOARD, "blocks"))
        self.vb = variantfile.load(os.path.join(VARIANTS, "variant-b.toml"))
        self.full = variantfile.load(os.path.join(VARIANTS, "full.toml"))

    def test_capabilities(self):
        doc = software.capabilities(self.vb, self.cat)
        self.assertEqual(doc["schema"], "opendap.variant-capabilities/v1")
        self.assertEqual((doc["board"], doc["variant"], doc["kind"]), ("tiny", "variant-b", "variant-b"))
        self.assertEqual((doc["present"], doc["absent"]), (["blk.core", "blk.mem"], ["blk.sensor"]))
        self.assertEqual(doc["provides"], [])                      # the sensor's interface left with the sensor
        self.assertEqual(doc["description_sections"], ["identity"])
        mem = next(b for b in doc["blocks"] if b["id"] == "blk.mem")
        self.assertEqual((mem["state"], mem["alternate"], mem["params"]), ("alternate", "mem-16", {"capacity_gb": 16}))
        full = software.capabilities(self.full, self.cat)
        self.assertEqual(full["provides"], ["cc.opendap.Blackbird.Hw.Fixture"])
        self.assertEqual(full["absent"], [])

    def test_devicetree(self):
        doc, dtso = software.devicetree(self.vb, self.cat, "variants/variant-b.toml")
        self.assertEqual(doc["schema"], "opendap.variant-devicetree/v1")
        by = {b["block"]: b for b in doc["blocks"]}
        self.assertEqual((by["blk.sensor"]["node"], by["blk.sensor"]["status"]), ("sensor0", "disabled"))
        self.assertEqual((by["blk.mem"]["node"], by["blk.mem"]["status"]), ("/memory@0", "okay"))
        self.assertIsNone(by["blk.core"]["node"])
        self.assertIn("no devicetree node", by["blk.core"]["skipped"])
        self.assertEqual(doc["counts"], {"okay": 1, "disabled": 1, "skipped": 1})
        self.assertIn('&sensor0 {\n\tstatus = "disabled";', dtso)
        self.assertIn('&{/memory@0} {\n\tstatus = "okay";', dtso)
        self.assertTrue(dtso.startswith("// Generated by odapkit variant") and "/plugin/;" in dtso)
        self.assertIn("blk.core", dtso.split("/plugin/;")[1])     # skipped blocks are named in the fragment
        self.assertEqual(software.devicetree(self.vb, self.cat, "variants/variant-b.toml"), (doc, dtso))

    def test_node_that_is_not_a_label_or_path_is_skipped(self):
        self.cat.blocks["blk.sensor"].software["devicetree"] = "usb-c-connector"
        doc, dtso = software.devicetree(self.vb, self.cat, "v.toml")
        sensor = next(b for b in doc["blocks"] if b["block"] == "blk.sensor")
        self.assertIsNone(sensor["node"])
        self.assertIn("not a devicetree label or path", sensor["skipped"])
        self.assertNotIn("usb-c-connector {", dtso)

    def test_markdown_software_cells(self):
        p = catalog.parse_software
        self.assertEqual(p("`sdhci` node, `status = \"okay\"`")["devicetree"], "sdhci")
        t = p("`ti,bq25798`, `ti,bq25792` (DKMS); board description `power` section")
        self.assertEqual((t["compatible"], t["description"], t["devicetree"]),
                         (["ti,bq25798", "ti,bq25792"], ["power"], None))
        t = p("`simple-audio-card` or audio-graph card; `cc.opendap.Blackbird.Hw.Audio.Dac`, `.Output`; description `audio` "
              "and `outputs` sections")
        self.assertEqual(t["provides"], ["cc.opendap.Blackbird.Hw.Audio.Dac", "cc.opendap.Blackbird.Hw.Audio.Output"])
        self.assertEqual(t["description"], ["audio", "outputs"])
        self.assertEqual(p("—"), {"devicetree": None, "compatible": [], "provides": [], "description": [], "note": "—"})


if __name__ == "__main__":
    unittest.main()
