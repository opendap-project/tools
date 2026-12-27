"""The TestBoard surface product rule tests build on (HL-20): t1's ProductBoard subclasses TestBoard and calls its
drawing helpers, so their public names, their parameters and the deprecated private aliases are pinned here. Read
from the source with ast, so it needs no KiCad.

Run from pcb/dru: python3 -m unittest discover tests
"""
import ast
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
DRU = os.path.join(HERE, "..")

# The public helpers and their parameters (after self). A change here breaks a consumer: bump it in a release note.
HELPERS = {
    "net": ["prefix"],
    "label": ["x", "y", "text", "size"],
    "footprint": ["x", "y", "attr"],
    "pad": ["fp", "x", "y", "size", "kind", "drill", "bga", "net", "shape"],
    "track": ["x1", "y1", "x2", "y2", "width", "layer", "net"],
    "via": ["x", "y", "drill", "diameter", "vtype", "layers", "net"],
    "text": ["x", "y", "layer", "height", "thickness", "text", "width", "angle", "italic", "mirrored"],
    "silk_line": ["x1", "y1", "x2", "y2", "width", "layer"],
    "rule_area": ["name", "x1", "y1", "x2", "y2"],
    "write_project": ["out_dir", "ignore_checks"],
    "add_row": ["label", "builder", "expect_rule", "expect_check", "count"],
    "add_net_class": ["name", "pattern"],
    "rule": ["name"],
    "save": ["out_dir", "ignore_checks"],
}
STATIC = {"v": ["limit", "fail", "kind"]}
FIXTURES = {"track_width", "track_clearance", "bga_pad_to_track", "bga_pad_size", "pad_size_pth", "via_drill",
            "via_ring", "via_diameter", "via_hole_to_hole", "hole_to_copper", "edge_clearance", "silk_thickness",
            "silk_height", "disallowed_via", "mask_web"}
# Kept for t1 until its own commit moves to the public names; removed in a later tag.
ALIASES = {"_net", "_label", "_footprint", "_pad", "_track", "_via", "_text", "_silk_line", "_rule_area", "_v",
           "_write_project"}


def methods():
    """Every method of TestBoard and the classes it inherits from in this folder: name -> FunctionDef."""
    out = {}
    for f in ("testboard.py", "testrows.py"):
        with open(os.path.join(DRU, f), encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.name in ("TestBoard", "FixtureRows"):
                for item in node.body:
                    if isinstance(item, ast.FunctionDef):
                        out[item.name] = item
    return out


def params(fn):
    names = [a.arg for a in fn.args.args]
    return names[1:] if names and names[0] == "self" else names


class Surface(unittest.TestCase):
    def test_public_helpers(self):
        got = methods()
        for name, want in {**HELPERS, **STATIC}.items():
            with self.subTest(helper=name):
                self.assertIn(name, got)
                self.assertEqual(params(got[name]), want)
                self.assertTrue(ast.get_docstring(got[name]), f"{name} has no docstring")
        for name in STATIC:
            self.assertIn("staticmethod", [ast.unparse(d) for d in got[name].decorator_list])

    def test_fixtures(self):
        got = methods()
        for name in FIXTURES:
            with self.subTest(fixture=name):
                self.assertIn(name, got)
                self.assertTrue(ast.get_docstring(got[name]), f"{name} has no docstring")

    def test_deprecated_aliases_forward(self):
        got = methods()
        for name in ALIASES:
            with self.subTest(alias=name):
                self.assertIn(name, got)
                self.assertIn("deprecated", ast.get_docstring(got[name]) or "")
                self.assertIn(f"self.{name[1:]}(" if name != "_v" else "TestBoard.v(", ast.unparse(got[name]))


if __name__ == "__main__":
    unittest.main()
