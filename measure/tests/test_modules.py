"""odw motion's engine is four modules and the tokens (HL-132): record.py records, analyze.py measures, frames.py
picks a contact sheet over analyze.py, tokens.py reads the design-system tokens, and cli.py parses the command line
and binds its helpers into the others. Each imports only the modules below it.

Run from this folder: python3 -m unittest discover tests
"""
import ast
import os
import unittest

MOTION = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "motion")
LOCAL = {"record", "analyze", "frames", "tokens", "cli", "motioncli", "capture", "analysis"}


def local_imports(name):
    tree = ast.parse(open(os.path.join(MOTION, f"{name}.py")).read())
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
    return found & LOCAL


class Layers(unittest.TestCase):
    def test_old_modules_are_gone(self):
        for old in ("motioncli.py", "capture.py", "analysis.py"):
            self.assertFalse(os.path.exists(os.path.join(MOTION, old)), old)

    def test_layering(self):
        for name in ("record", "analyze", "tokens"):
            self.assertEqual(local_imports(name), set(), name)
        self.assertEqual(local_imports("frames"), {"analyze"})
        self.assertEqual(local_imports("cli"), {"record", "analyze", "frames", "tokens"})
        self.assertEqual(local_imports("__main__"), {"cli"})


if __name__ == "__main__":
    unittest.main()
