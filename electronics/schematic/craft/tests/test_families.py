"""The schematic craft check's families: which module holds each check, the CRAFT ids each check reports and the
order run() calls them in, against the golden list taken from schmodel.py and schdesign.py before the split
(HL-128). No KiCad."""
import ast
import os
import re
import sys
import unittest

CRAFT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, CRAFT)
sys.path.insert(0, os.path.join(CRAFT, "..", "..", "craft"))
sys.path.insert(0, os.path.join(CRAFT, "..", "..", "..", "core", "kicad"))

# family -> function -> the CRAFT ids it reports; their union is the set schmodel.py and schdesign.py reported
GOLDEN = {
    "symbols": {"check_symbol": [121, 122, 123, 124, 125, 126, 127, 128, 129, 130, 131, 140]},
    "nets": {"check_power_symbol": [85], "check_labels": [84, 114, 150], "check_configured": [85, 155]},
    "fields": {"check_fields": [140, 141, 143, 144, 145, 146, 147, 148]},
    "schdesign": {
        "run": [80], "_project": [100, 101, 158], "_title_block": [80], "_paper_and_block": [81, 82, 110, 115],
        "_text": [102, 103, 173, 176], "_geometry": [86, 153, 154], "_parts": [116, 133], "_rail_table": [172],
        "_overviews": [110, 111], "_sheet_pins": [82, 112, 113, 151],
    },
}
BEFORE = {80, 81, 82, 84, 85, 86, 100, 101, 102, 103, 110, 111, 112, 113, 114, 115, 116, 121, 122, 123, 124, 125,
          126, 127, 128, 129, 130, 131, 133, 140, 141, 143, 144, 145, 146, 147, 148, 150, 151, 153, 154, 155, 158,
          172, 173, 176}
# the order run() calls the checks in: the project, each sheet's blocks, then the hierarchy
RUN_ORDER = ["_project", "_title_block", "_paper_and_block", "_text", "_geometry", "_parts", "nets.check_labels",
             "_rail_table", "_overviews", "_sheet_pins", "nets.check_configured", "_embedded"]


def functions(module):
    path = os.path.join(CRAFT, module + ".py")
    with open(path, encoding="utf-8") as fh:
        src = fh.read()
    lines = src.split("\n")
    return {n.name: "\n".join(lines[n.lineno - 1:n.end_lineno])
            for n in ast.parse(src).body if isinstance(n, ast.FunctionDef)}


class Families(unittest.TestCase):
    def test_each_family_holds_its_checks_and_their_ids(self):
        for family, checks in GOLDEN.items():
            got = {}
            for name, body in functions(family).items():
                ids = sorted({int(i) for i in re.findall(r'c\["CRAFT-(\d+)"\]', body)})
                if ids:
                    got[name] = ids
            self.assertEqual(got, checks, family)

    def test_the_families_report_exactly_what_the_single_module_did(self):
        self.assertEqual({i for checks in GOLDEN.values() for ids in checks.values() for i in ids}, BEFORE)
        self.assertEqual(functions("schmodel").keys() & {"check_symbol", "net_name_problem", "value_problem"}, set())

    def test_run_calls_every_block_in_the_same_order(self):
        run = functions("schdesign")["run"]
        self.assertEqual(re.findall(r"\n    +((?:nets\.)?_?(?:check_)?\w+)\((?:design|s)\b", run), RUN_ORDER)

    def test_no_function_breaks_the_size_rule(self):
        for family in list(GOLDEN) + ["schmodel"]:
            for name, body in functions(family).items():
                self.assertLessEqual(body.count("\n") + 1, 80, f"{family}.{name}")

    def test_the_rules_stay_importable_from_schmodel(self):
        import schmodel
        for name in ("check_symbol", "net_name_problem", "rail_like", "active_low_problem", "value_problem",
                     "ref_prefix", "VALUE_UNIT", "URL", "CONSTRAINT"):
            self.assertTrue(hasattr(schmodel, name), name)

    def test_every_family_is_bound(self):
        for family in ("symbols", "nets", "fields", "schdesign"):
            mod = __import__(family)
            mod.bind({"GROUND": "g", "lower": 1})
            self.assertEqual((mod.GROUND, hasattr(mod, "lower")), ("g", False))


if __name__ == "__main__":
    unittest.main()
