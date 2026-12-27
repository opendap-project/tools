#!/usr/bin/env python3
"""Tests for craftlimits.py, the CRAFT limits the generators draw with, read from tools electronics/craft/rules.toml
(HL-137): no consumer keeps a copy.

- the generators take the limits they draw with from the rules data, each the value its rule's row states, and
  equal to what the craft engine's own loader (craft/craftrules.py) reads from the same file;
- a missing file, a wrong schema, a missing rule or limit, or a missing CRAFT-02 text size stops with an error
  that names the file and the CRAFT id: there are no defaults.

Run: odw library test --data DIR --out DIR test_craftlimits
"""
from __future__ import annotations

import glob
import os
import re
import sys
import tempfile
import unittest

import libenv  # noqa: E402,F401  the library under test
import bga  # noqa: E402
import craftlimits  # noqa: E402
import generic  # noqa: E402
import kifootprint  # noqa: E402
import kisymbol  # noqa: E402


sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "craft"))
import craftrules  # noqa: E402  the craft engine's own reading of rules.toml

RULE = '[[rule]]\nid = "%s"\n[rule.limits]\n%s\n'


def write(d, text):
    path = os.path.join(d, "rules.toml")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


class Values(unittest.TestCase):
    def test_the_generators_draw_with_the_file(self):
        lim = craftlimits.limit
        self.assertEqual(kifootprint.SILK_W, lim("CRAFT-05", "silk_stroke_mm"))
        self.assertEqual(kifootprint.SILK_PAD_CLR, lim("CRAFT-07", "silk_to_pad_mm"))
        self.assertEqual(kifootprint.SILK_EDGE_CLR, lim("CRAFT-08", "silk_to_edge_mm"))
        self.assertEqual((kifootprint.REF_SIZE, kifootprint.REF_W), craftlimits.text_size(1.0))
        self.assertEqual(kisymbol.G, lim("CRAFT-122", "pin_grid_mm"))
        self.assertEqual(kisymbol.PIN_LEN, lim("CRAFT-121", "pin_length_min_mm"))
        self.assertEqual(kisymbol.PIN_STEP, lim("CRAFT-121", "pin_length_step_mm"))
        self.assertEqual(kisymbol.PIN_LEN_MAX, lim("CRAFT-121", "pin_length_max_mm"))
        self.assertEqual(generic.BODY_W, lim("CRAFT-128", "body_stroke_mm"))
        self.assertEqual(bga.REF_TEXT, craftlimits.text_size(1.0))
        self.assertEqual((bga.SILK_W, bga.SILK_PAD_CLR, bga.G, bga.PIN_LEN, bga.PIN_LEN_MAX),
                         (kifootprint.SILK_W, kifootprint.SILK_PAD_CLR, kisymbol.G, kisymbol.PIN_LEN,
                          kisymbol.PIN_LEN_MAX))

    def test_the_values_are_the_rows(self):
        # the standard's rows (CRAFT-02, -05, -07, -08, -121, -122, -126, -128), as the generators always drew them
        self.assertEqual(craftlimits.text_size(1.0), (1.0, 0.15))
        self.assertEqual((kifootprint.SILK_W, kifootprint.SILK_PAD_CLR, kifootprint.SILK_EDGE_CLR), (0.15, 0.15, 0.5))
        self.assertEqual((kisymbol.G, kisymbol.PIN_LEN, kisymbol.PIN_STEP, kisymbol.PIN_LEN_MAX), (2.54, 2.54, 1.27, 7.62))
        self.assertEqual(craftlimits.limit("CRAFT-126", "unit_pins_max"), 64)
        self.assertEqual(generic.BODY_W, 0.254)

    def test_every_limit_the_generators_draw_is_the_rules_data(self):
        """Every limit any generator or library check reads (each limit("CRAFT-nn", "key") call in library/ and
        tests/libcheck.py, and text_size's CRAFT-02 text_set_mm) equals the craft engine's own reading of rules.toml."""
        rules = craftrules.load(craftlimits.PATH)
        self.assertEqual(os.path.realpath(craftlimits.PATH), os.path.realpath(craftrules.RULES))
        here = os.path.dirname(os.path.abspath(__file__))
        used = {("CRAFT-02", "text_set_mm")}
        for path in glob.glob(os.path.join(here, "..", "*.py")) + [os.path.join(here, "libcheck.py")]:
            with open(path, encoding="utf-8") as fh:
                used |= set(re.findall(r'limit\("(CRAFT-\d+)", "(\w+)"', fh.read()))
        self.assertGreaterEqual(used, {("CRAFT-05", "silk_stroke_mm"), ("CRAFT-07", "silk_to_pad_mm"),
                                       ("CRAFT-08", "silk_to_edge_mm"), ("CRAFT-121", "pin_length_min_mm"),
                                       ("CRAFT-121", "pin_length_step_mm"), ("CRAFT-121", "pin_length_max_mm"),
                                       ("CRAFT-122", "pin_grid_mm"), ("CRAFT-126", "unit_pins_max"),
                                       ("CRAFT-128", "body_stroke_mm")})
        for rule_id, key in sorted(used):
            with self.subTest(rule=rule_id, key=key):
                self.assertEqual(craftlimits.limit(rule_id, key), rules.limit(rule_id, key))


class Refusals(unittest.TestCase):
    def test_a_missing_file(self):
        with self.assertRaisesRegex(craftlimits.CraftLimitError, "nowhere.toml: cannot read"):
            craftlimits.load("/nonexistent/nowhere.toml")

    def test_a_wrong_schema(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaisesRegex(craftlimits.CraftLimitError, "opendap.craft-rules/v1"):
                craftlimits.load(write(d, 'schema = "opendap.other/v1"\n'))

    def test_a_missing_rule_or_limit(self):
        with tempfile.TemporaryDirectory() as d:
            path = write(d, 'schema = "opendap.craft-rules/v1"\n\n' + RULE % ("CRAFT-05", "silk_stroke_mm = 0.15")
                         + RULE % ("CRAFT-07", "other_mm = 1"))
            limits = craftlimits.load(path)
            self.assertEqual(craftlimits.limit("CRAFT-05", "silk_stroke_mm", limits, path), 0.15)
            with self.assertRaisesRegex(craftlimits.CraftLimitError, "rules.toml: no CRAFT-07 silk_to_pad_mm"):
                craftlimits.limit("CRAFT-07", "silk_to_pad_mm", limits, path)
            with self.assertRaisesRegex(craftlimits.CraftLimitError, "no CRAFT-08 silk_to_edge_mm"):
                craftlimits.limit("CRAFT-08", "silk_to_edge_mm", limits, path)

    def test_a_missing_text_size(self):
        with self.assertRaisesRegex(craftlimits.CraftLimitError, "no CRAFT-02 text_set_mm entry of 1.2 mm"):
            craftlimits.text_size(1.2)


if __name__ == "__main__":
    unittest.main()
