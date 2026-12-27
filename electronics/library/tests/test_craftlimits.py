#!/usr/bin/env python3
"""Tests for craftlimits.py, the CRAFT limits the generators draw with (craft-limits.toml).

- the generators take the limits they draw with from the file, each the value of its rule's row;
- a missing file, a wrong schema, a missing rule or limit, or a missing CRAFT-02 text size stops with an error
  that names the file and the CRAFT id: there are no defaults.
The copy itself is checked against the craft rules of the pinned tools release by the shared hook
craft-limits-current.

Run: odw library test --data DIR --out DIR test_craftlimits
"""
from __future__ import annotations

import os
import tempfile
import unittest

import libenv  # noqa: E402,F401  the library under test
import bga  # noqa: E402
import craftlimits  # noqa: E402
import generic  # noqa: E402
import kifootprint  # noqa: E402
import kisymbol  # noqa: E402


def write(d, text):
    path = os.path.join(d, "craft-limits.toml")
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


class Refusals(unittest.TestCase):
    def test_a_missing_file(self):
        with self.assertRaisesRegex(craftlimits.CraftLimitError, "nowhere.toml: cannot read"):
            craftlimits.load("/nonexistent/nowhere.toml")

    def test_a_wrong_schema(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaisesRegex(craftlimits.CraftLimitError, "opendap.craft-limits/v1"):
                craftlimits.load(write(d, 'schema = "opendap.other/v1"\n'))

    def test_a_missing_rule_or_limit(self):
        with tempfile.TemporaryDirectory() as d:
            path = write(d, 'schema = "opendap.craft-limits/v1"\n\n[limits]\n"CRAFT-05" = { silk_stroke_mm = 0.15 }\n')
            limits = craftlimits.load(path)
            self.assertEqual(craftlimits.limit("CRAFT-05", "silk_stroke_mm", limits, path), 0.15)
            with self.assertRaisesRegex(craftlimits.CraftLimitError, "craft-limits.toml: no CRAFT-07 silk_to_pad_mm"):
                craftlimits.limit("CRAFT-07", "silk_to_pad_mm", limits, path)
            with self.assertRaisesRegex(craftlimits.CraftLimitError, "no CRAFT-05 silk_mm"):
                craftlimits.limit("CRAFT-05", "silk_mm", limits, path)

    def test_a_missing_text_size(self):
        with self.assertRaisesRegex(craftlimits.CraftLimitError, "no CRAFT-02 text_set_mm entry of 1.2 mm"):
            craftlimits.text_size(1.2)


if __name__ == "__main__":
    unittest.main()
