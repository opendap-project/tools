"""The PCB craft check's families: which module holds each check, the CRAFT ids each check reports, and the order the
entry runs them, against the golden list taken from the single-file check before the split (HL-127). No KiCad."""
import inspect
import os
import re
import sys
import unittest

CRAFT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, CRAFT)
sys.path.insert(0, os.path.join(CRAFT, "..", "..", "craft"))
sys.path.insert(0, os.path.join(CRAFT, "..", "..", "..", "core", "kicad"))

# family -> check -> the CRAFT ids it reports (from pcb-craft-check.py as it stood before the split)
GOLDEN = {
    "checks_silk": {
        "check_refdes": ["CRAFT-10", "CRAFT-11", "CRAFT-12"], "fab_body": [], "check_pin1": ["CRAFT-13"],
        "check_power_marks": ["CRAFT-14"], "check_silk_edge": ["CRAFT-08"],
        "check_markings": ["CRAFT-20", "CRAFT-21", "CRAFT-22", "CRAFT-23", "CRAFT-24"],
    },
    "checks_mech": {
        "check_placement": ["CRAFT-30", "CRAFT-31", "CRAFT-32", "CRAFT-33"], "check_symmetry": ["CRAFT-34"],
        "check_mounting": ["CRAFT-36"],
    },
    "checks_copper": {
        "check_copper": ["CRAFT-42", "CRAFT-44", "CRAFT-46", "CRAFT-48", "CRAFT-51"],
        "check_zones": ["CRAFT-49", "CRAFT-50"],
    },
}
# the order main() runs the checks in
RUN_ORDER = ["check_refdes", "check_pin1", "check_power_marks", "check_silk_edge", "check_markings", "check_placement",
             "check_symmetry", "check_mounting", "check_copper", "check_zones", "docscheck.check_docs",
             "flexcheck.check"]


class Families(unittest.TestCase):
    def test_each_family_holds_its_checks_and_their_ids(self):
        for family, checks in GOLDEN.items():
            mod = __import__(family)
            got = {n: sorted(set(re.findall(r'"(CRAFT-\d+)"', inspect.getsource(f))))
                   for n, f in inspect.getmembers(mod, inspect.isfunction)
                   if f.__module__ == family and (n.startswith("check_") or n == "fab_body")}
            self.assertEqual(got, checks, family)

    def test_the_entry_runs_every_check_in_the_same_order(self):
        with open(os.path.join(CRAFT, "pcb-craft-check.py"), encoding="utf-8") as fh:
            src = fh.read()
        main = src[src.index("def main("):]
        calls = [c.split(".", 1)[1] if c.startswith("checks_") else c
                 for c in re.findall(r"\n        ((?:\w+\.)?check\w*)\(b", main)]
        self.assertEqual(calls, RUN_ORDER)
        self.assertNotRegex(src, r"\ndef (check_\w+|fab_body)\(")   # the entry keeps no check of its own

    def test_every_family_is_bound_and_given_pcbnew(self):
        for family in GOLDEN:
            mod = __import__(family)
            mod.bind({"GRID": 0.5, "lower": 1})
            self.assertEqual((mod.GRID, hasattr(mod, "lower")), (0.5, False))
            mod.use("pcbnew-module")
            self.assertEqual(mod.pcbnew, "pcbnew-module")


if __name__ == "__main__":
    unittest.main()
