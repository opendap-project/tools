"""core/kicad/sexpr_span.py: S-expression spans in a KiCad file's text, for tools that edit a file in place and keep
every byte they do not change (odw variant's writers, the schematic generator's library reads). Python 3.9."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import sexpr_span  # noqa: E402

TEXT = '(kicad_sch (version 1) (symbol (lib_id "a(b") (property "Value" "say \\"hi\\" (x)")) (symbol (lib_id "c")))'


class End(unittest.TestCase):
    def test_the_end_of_the_list_that_opens_at_start(self):
        self.assertEqual(sexpr_span.end(TEXT, 0), len(TEXT))
        at = TEXT.index("(version")
        self.assertEqual(TEXT[at:sexpr_span.end(TEXT, at)], "(version 1)")

    def test_parentheses_and_escaped_quotes_inside_strings_do_not_count(self):
        at = TEXT.index("(property")
        self.assertEqual(TEXT[at:sexpr_span.end(TEXT, at)], '(property "Value" "say \\"hi\\" (x)")')

    def test_an_unbalanced_list_is_a_value_error(self):
        with self.assertRaises(ValueError):
            sexpr_span.end("(a (b)", 0)
        with self.assertRaises(ValueError):
            sexpr_span.end('(a ")"', 0)


class Children(unittest.TestCase):
    def test_the_lists_directly_inside_with_their_heads(self):
        kids = sexpr_span.children(TEXT, (0, len(TEXT)))
        self.assertEqual([k[2] for k in kids], ["version", "symbol", "symbol"])
        self.assertEqual([TEXT[s:e] for s, e, _ in kids][0], "(version 1)")

    def test_a_list_inside_a_string_is_no_child(self):
        sym = sexpr_span.children(TEXT, (0, len(TEXT)))[1]
        self.assertEqual([k[2] for k in sexpr_span.children(TEXT, sym)], ["lib_id", "property"])

    def test_first_child_by_head_and_its_string_argument(self):
        sym = sexpr_span.children(TEXT, (0, len(TEXT)))[1]
        prop = sexpr_span.first(TEXT, sym, "property")
        self.assertEqual(sexpr_span.str_arg(TEXT, prop), "Value")
        self.assertEqual(sexpr_span.str_arg(TEXT, sexpr_span.first(TEXT, sym, "lib_id")), "a(b")
        self.assertIsNone(sexpr_span.first(TEXT, sym, "footprint"))
        self.assertIsNone(sexpr_span.str_arg(TEXT, sexpr_span.first(TEXT, (0, len(TEXT), ""), "version")))

    def test_root_is_the_top_level_list_after_any_leading_text(self):
        self.assertEqual(sexpr_span.root("\n  " + TEXT), (3, 3 + len(TEXT)))

    def test_unquote_reads_escapes_as_kicad_writes_them(self):
        self.assertEqual(sexpr_span.unq('say \\"hi\\"\\nnext \\\\'), 'say "hi"\nnext \\')


if __name__ == "__main__":
    unittest.main()
