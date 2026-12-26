"""core/kicad/sexpr_write.py: KiCad's number and string forms, and write() as the inverse of sexpr.parse.

The round trip parse(write(x)) == x runs on a sheet the schematic generator wrote (fixtures/generated.kicad_sch,
a copy of electronics/schematic/gen's fixture golden), on each of its top-level forms, and on strings that need
escapes. Python 3.9 (KiCad's)."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import sexpr  # noqa: E402
import sexpr_write as w  # noqa: E402

with open(os.path.join(HERE, "fixtures", "generated.kicad_sch"), encoding="utf-8") as _fh:
    SHEET = _fh.read()


class Numbers(unittest.TestCase):
    def test_kicad_number_forms(self):
        self.assertEqual([w.n(0), w.n(-0.0), w.n(2.0), w.n(-2), w.n(1.27), w.n(0.1524), w.n(1.000049), w.n("3.5")],
                         ["0", "0", "2", "-2", "1.27", "0.1524", "1", "3.5"])

    def test_rounding_to_four_places(self):
        self.assertEqual(w.n(12.70004), "12.7")
        self.assertEqual(w.n(-0.00004), "0")


class Strings(unittest.TestCase):
    CASES = ["", "R", "10 kΩ", 'a "b"', "back\\slash", "two\nlines", "{CTRL}", "${ODAP_LIBS_DIR}/kicad"]

    def test_quoted_strings_parse_back(self):
        for s in self.CASES:
            self.assertEqual(sexpr.parse("(x %s)" % w.q(s))[1], s, s)

    def test_quote_escapes(self):
        self.assertEqual(w.q('a "b"\\\n'), '"a \\"b\\"\\\\\\n"')
        self.assertEqual(w.q(5), '"5"')


class RoundTrip(unittest.TestCase):
    def test_generated_sheet(self):
        tree = sexpr.parse(SHEET)
        self.assertEqual(sexpr.parse(w.write(tree)), tree)

    def test_each_top_level_form(self):
        tree = sexpr.parse(SHEET)
        heads = set()
        for form in tree[1:]:
            if isinstance(form, list):
                heads.add(form[0])
                self.assertEqual(sexpr.parse(w.write(form)), form, form[0])
        for head in ("lib_symbols", "symbol", "wire", "label", "hierarchical_label", "table", "text_box",
                     "rectangle", "junction", "title_block"):
            self.assertIn(head, heads)

    def test_atoms_quoted_only_when_needed(self):
        self.assertEqual(w.write(["at", "1.27", "-2", "0"]), "(at 1.27 -2 0)")
        self.assertEqual(w.write(["property", "Value", "10 kΩ"]), '(property Value "10 kΩ")')
        self.assertEqual(w.write(["x", "", "a(b", 'q"', ["y"]]), '(x "" "a(b" "q\\"" (y))')

    def test_strings_with_escapes(self):
        form = ["text", "two\nlines", 'say "hi"', "c:\\path"]
        self.assertEqual(sexpr.parse(w.write(form)), form)


if __name__ == "__main__":
    unittest.main()
