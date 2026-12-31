#!/usr/bin/env python3
"""The symbol checks of the library suites (test_library.py has the full list): pins against the datasheet pin
tables and the footprint pads, the part records, no product content in the data, and the craft standard's symbol
rules on every symbol library (CRAFT-121, -122, -125, -126, -130) with a bad fixture failing each."""

from __future__ import annotations

import glob
import os
import unittest

import libenv  # noqa: F401  the library under test (ODAP_LIBRARY_DATA, ODAP_LIBRARY_OUT)
from libcheck import (  # noqa: E402
    BAD_SYMBOL, HERE, PARTS, PIN_LENGTHS, PRODUCT_CONTENT, ROOT,
    all_part_records, find, fp_path, is_copper_pad, kigen, load_pin_table, norm, parse,
    part_record_errors, pin_length_for, pin_table_errors, pin_table_path, read_fp, record_errors, series_errors, series_overlaps, sym_of, sym_pins,
    symbol_findings,
)


class Symbols(unittest.TestCase):
    def test_fields(self):
        for part in PARTS:
            with self.subTest(part=part["part"]["mpn"]):
                sym = sym_of(part)
                self.assertIsNotNone(sym)
                props = {p[1]: p[2] for p in find(sym, "property")}
                for k in ("Manufacturer", "MPN", "Datasheet", "Footprint", "Description"):
                    self.assertTrue(props.get(k), "%s empty" % k)
                self.assertEqual(props["MPN"], part["part"]["mpn"])
                lib, name = props["Footprint"].split(":")
                self.assertTrue(os.path.exists(os.path.join(ROOT, "footprints", lib + ".pretty", name + ".kicad_mod")))

    def test_pins_on_grid(self):  # CRAFT-122: 2.54 mm (this test used to accept 1.27 mm and missed it)
        for part in PARTS:
            with self.subTest(part=part["part"]["mpn"]):
                for p in sym_pins(sym_of(part)):
                    for v in p["at"]:
                        self.assertAlmostEqual(v / 2.54, round(v / 2.54), places=4, msg=p)

    def test_pins_match_datasheet(self):
        """Symbol pins against the datasheet's pin table, transcribed separately in pins/<part>.toml."""
        for part in PARTS:
            pt = part["part"]
            with self.subTest(part=pt["mpn"]):
                table, path = load_pin_table(part)
                if pt.get("sheet_pins", "").startswith("none:"):
                    self.assertIsNone(table, "%s exists but the part says sheet_pins = none" % path)
                    continue  # the datasheet has no pin table; the reason is recorded in the data
                self.assertIsNotNone(table, "no pin table: write %s or set sheet_pins = \"none: <reason>\"" % path)
                self.assertEqual(pin_table_errors(table, part), [], path)
                table = table["pins"]
                # pins the table does not list (switch and shell terminals) carry not_in_sheet with the reason
                mine = {p.get("sheet_number", p["number"]): p.get("sheet_name", p["name"])
                        for p in part["pins"] if not p.get("not_in_sheet")}
                self.assertEqual(sorted(mine), sorted(table), "pin numbers differ from %s" % path)
                for n, name in mine.items():
                    self.assertEqual(norm(name), norm(table[n]), "pin %s" % n)

    def test_pin_table_schema_rejects(self):
        part = {"part": {"datasheet_rev": "Rev A"}}
        good = {"datasheet_rev": "Rev A", "cite": "Table 2, p. 2", "pins": {"1": "A"}}
        self.assertEqual(pin_table_errors(good, part), [])
        for bad in ({**good, "extra": 1}, {**good, "datasheet_rev": "Rev B"}, {**good, "cite": "Table 2"},
                    {**good, "pins": {}}, {**good, "pins": {"1": ""}}):
            self.assertNotEqual(pin_table_errors(bad, part), [], bad)

    def test_pin_tables_belong_to_parts(self):
        known = {pin_table_path(p) for p in PARTS}
        for path in glob.glob(os.path.join(kigen.PARTS, "*", "pins", "*.toml")):
            self.assertIn(path, known, "pin table without a part data file")

    def test_lifecycle_and_second_sources(self):  # PLIB-003
        records = all_part_records()
        for pt in records:
            with self.subTest(part=pt["mpn"]):
                self.assertEqual(part_record_errors(pt), [])
        every = {pt["mpn"] for pt in records}  # P-58: every part carries both fields
        self.assertEqual(every - {pt["mpn"] for pt in records if "lifecycle" in pt}, set(), "lifecycle missing")
        self.assertEqual(every - {pt["mpn"] for pt in records if "second_sources" in pt}, set(), "second_sources missing")

    def test_no_product_content(self):  # libs README: a part's data says what the part is
        """No product content in the library data: no BOM line or version, no product ADR, no T1 use,
        no BOM choice (`second_source`), no read of a board's files. Those live with the board."""
        files = [f for f in glob.glob(os.path.join(HERE, "**", "*.toml"), recursive=True)]
        for f in files:
            with open(f, encoding="utf-8") as fh:
                for i, line in enumerate(fh, 1):
                    with self.subTest(file=os.path.relpath(f, ROOT), line=i):
                        self.assertIsNone(PRODUCT_CONTENT.search(line), line.strip())

    def test_no_product_content_pattern(self):
        for bad in ('second_source = "X (BOM v1 line 3)"', "# from board BOM v1.5", "matching BOM v1 line 127",
                    "the T1 fits it under board ADR 0022", "Codec (unused in the T1)", 'board_pinout = "x.csv"',
                    "the T1 configuration", "# replaced in the T1 by the X"):
            self.assertIsNotNone(PRODUCT_CONTENT.search(bad), bad)
        for good in ('second_sources = [{ part = "X" }]', "T1,VSS", "Housing UL94V-HB (drawing BOM items 13-14)",
                     "Maxim T1633-4 package"):
            self.assertIsNone(PRODUCT_CONTENT.search(good), good)

    def test_series_record_schema(self):
        good = {"series": {"name": "RC", "manufacturer": "Yageo", "codes": ["RC0402*", "RC0603*"],
                           "datasheet": "yageo/rc-series/datasheet",
                           "lifecycle": {"status": "Not stated"}, "notes": ["n"]}}
        self.assertEqual(series_errors(good), [])
        for bad, want in (
                ({"part": {}}, "series: one [series] table and nothing else"),
                ({"series": dict(good["series"], extra=1)}, "series: keys"),
                ({"series": dict(good["series"], codes=[])}, "codes:"),
                ({"series": dict(good["series"], codes=["RC*"])}, "codes:"),           # prefix too short
                ({"series": dict(good["series"], codes=["RC04?2*"])}, "codes:"),       # only a trailing *
                ({"series": dict(good["series"], codes=["RC0402"])}, "codes:"),        # no *
                ({"series": dict(good["series"], datasheet="")}, "datasheet"),
                ({"series": dict(good["series"], lifecycle={"status": "Active"})}, "lifecycle: no source")):
            self.assertTrue(any(want in e for e in series_errors(bad)), (bad, series_errors(bad)))

    def test_series_codes_overlap_is_refused(self):
        a = {"series": {"name": "A", "manufacturer": "M", "codes": ["RC04*"], "datasheet": "x"}}
        b = {"series": {"name": "B", "manufacturer": "M", "codes": ["RC0402*"], "datasheet": "y"}}
        self.assertTrue(any("RC0402*" in e and "RC04*" in e for e in series_overlaps([("a", a), ("b", b)])))
        c = {"series": {"name": "C", "manufacturer": "Other", "codes": ["RC0402*"], "datasheet": "z"}}
        self.assertEqual(series_overlaps([("a", a), ("c", c)]), [])     # another maker's codes

    def test_part_record_schema_rejects(self):
        good = {"lifecycle": {"status": "Active", "source": "TI product page", "read": "2026-10-24"},
                "second_sources": [{"part": "X1", "note": "same land"}]}
        self.assertEqual(part_record_errors(good), [])
        self.assertEqual(part_record_errors({"lifecycle": {"status": "Not stated"}, "second_sources": []}), [])
        self.assertEqual(part_record_errors({}), [])  # optional unless required
        self.assertEqual(part_record_errors({}, required=True),
                         ["lifecycle: missing (PLIB-003)", "second_sources: missing ([] when none is named)"])
        self.assertEqual(part_record_errors(good, required=True), [])
        for bad in ({"lifecycle": {"status": "Active"}},
                    {"lifecycle": {"status": "Active", "source": "TI", "read": "Oct 2026"}},
                    {"lifecycle": {"status": "Active", "source": "TI", "read": "2026-10-24", "stock": 5}},
                    {"second_sources": "X1"}, {"second_sources": [{"note": "no part"}]},
                    {"second_sources": [{"part": "X1", "price": "1"}]}, {"orderable": "X1-T"}, {"orderable": []},
                    {"orderable": [" X1-T"]}, {"orderable": [""]}):
            self.assertNotEqual(part_record_errors(bad), [], bad)

    def test_record_schema_rejects(self):  # PLIB-003: a part without generator data
        good = {"part": {"mpn": "X1", "manufacturer": "Maker", "datasheet": "https://x", "datasheet_rev": "A",
                         "lifecycle": {"status": "Active", "source": "Maker product page", "read": "2026-12-31"},
                         "second_sources": [], "notes": ["n"]}}
        self.assertEqual(record_errors(good, set()), [])
        self.assertEqual(record_errors({"part": {**good["part"], "lifecycle": {"status": "Not stated"}}}, set()), [])
        self.assertEqual(record_errors({"part": {**good["part"], "orderable": ["X1 32.768kHz 7pF"]}}, set()), [])
        for bad in ({}, {"part": good["part"], "pins": []},
                    {"part": {k: v for k, v in good["part"].items() if k != "lifecycle"}},
                    {"part": {k: v for k, v in good["part"].items() if k != "second_sources"}},
                    {"part": {k: v for k, v in good["part"].items() if k != "manufacturer"}},
                    {"part": {**good["part"], "symbol": "X1"}}, {"part": {**good["part"], "price": "1"}},
                    {"part": {**good["part"], "lifecycle": {"status": "Active"}}}):
            self.assertNotEqual(record_errors(bad, set()), [], bad)
        self.assertNotEqual(record_errors(good, {"X1"}), [], "a part with generator data keeps its fields there")

    def test_pins_match_pads(self):
        for part in PARTS:
            with self.subTest(part=part["part"]["mpn"]):
                _, pads = read_fp(fp_path(part))
                padnums = {p["number"] for p in pads if is_copper_pad(p) and p["number"]}
                symnums = {p["number"] for p in sym_pins(sym_of(part))}
                self.assertEqual(sorted(symnums), sorted(padnums))
                self.assertEqual(len(symnums), len(part["pins"]), "duplicate pin numbers")


class SymbolRules(unittest.TestCase):
    def test_libraries(self):
        for path in sorted(glob.glob(os.path.join(ROOT, "symbols", "*.kicad_sym"))):
            with self.subTest(lib=os.path.basename(path)):
                self.assertEqual(symbol_findings(parse(open(path).read())), [])

    def test_bad_fixture_fails_every_rule(self):
        rules = {r for r, _ in symbol_findings(parse(BAD_SYMBOL))}
        self.assertEqual(rules, {"CRAFT-121", "CRAFT-122", "CRAFT-125", "CRAFT-126", "CRAFT-130"})

    def test_pin_length_rule(self):
        self.assertEqual([pin_length_for(["9" * k]) for k in range(1, 7)], [2.54, 3.81, 5.08, 6.35, 7.62, 7.62])
        for k in range(1, 6):
            self.assertIn(round(pin_length_for(["9" * k]), 4), PIN_LENGTHS)


if __name__ == "__main__":
    unittest.main()
