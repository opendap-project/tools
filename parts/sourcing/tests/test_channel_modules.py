"""The sourcing channels are one module per channel (HL-129): channels/fetcher.py holds the cached fetcher;
digikey.py, findchips.py, lcsc.py and keyed.py one adapter family each; channels/__init__.py the collection.
The fetcher imports the model only; an adapter imports the fetcher and the model only, never another adapter.

Run from parts/: python3 -m unittest discover -s sourcing/tests
"""
import ast
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.join(HERE, "..", "channels")
sys.path.insert(0, os.path.join(HERE, "..", ".."))  # parts/

ADAPTERS = ("digikey", "findchips", "lcsc", "keyed")


def relative_imports(name):
    tree = ast.parse(open(os.path.join(PKG, f"{name}.py")).read())
    return {("." * n.level) + (n.module or "") for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.level}


class ChannelModules(unittest.TestCase):
    def test_old_modules_are_gone(self):
        for old in ("channels.py", "keyed.py"):
            self.assertFalse(os.path.exists(os.path.join(HERE, "..", old)), old)

    def test_adapters_import_only_fetcher_and_model(self):
        self.assertLessEqual(relative_imports("fetcher"), {"..model"})
        for a in ADAPTERS:
            self.assertLessEqual(relative_imports(a), {".fetcher", "..model"}, a)

    def test_collection_keeps_its_names(self):
        from sourcing import channels
        for n in ("Fetcher", "FetchError", "DEFAULT_CACHE", "now_iso", "collect", "keyed_available", "KEYED",
                  "ALL_CHANNELS", "parse_digikey_listing", "parse_digikey_detail", "parse_findchips", "parse_jlc",
                  "JLC_URL",
                  "parse_mouser_api", "parse_element14_api", "parse_arrow_api", "parse_tti_api"):
            self.assertTrue(hasattr(channels, n), n)
        self.assertEqual(set(channels.KEYED), {"mouser", "newark", "arrow", "tti"})


if __name__ == "__main__":
    unittest.main()
