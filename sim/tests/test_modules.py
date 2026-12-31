"""odw sim's engine is three modules (HL-122): study.py loads checks.toml and its models, runner.py runs checks,
cli.py parses arguments and prints. Each imports only the layers below it.

Run from this folder: python3 -m unittest discover tests
"""
import ast
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

LOCAL = {"study", "runner", "cli", "ngspice", "simchecks"}


def local_imports(name):
    tree = ast.parse(open(os.path.join(ROOT, f"{name}.py")).read())
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
    return found & LOCAL


class Layers(unittest.TestCase):
    def test_old_engine_is_gone(self):
        self.assertFalse(os.path.exists(os.path.join(ROOT, "simchecks.py")))

    def test_layering(self):
        self.assertEqual(local_imports("study"), set())
        self.assertEqual(local_imports("runner"), {"study", "ngspice"})
        self.assertEqual(local_imports("cli"), {"study", "runner", "ngspice"})
        self.assertEqual(local_imports("__main__"), {"cli"})

    def test_public_functions(self):
        import cli
        import runner
        import study
        for mod, names in ((study, ("discover", "load_study", "model_state", "fetch_model", "ConfigError")),
                           (runner, ("run_check", "values_of", "within", "render_netlist")),
                           (cli, ("main", "parse", "table"))):
            for n in names:
                self.assertTrue(callable(getattr(mod, n, None)), f"{mod.__name__}.{n}")

    def test_values_and_limits(self):
        import runner
        c = {"measure": "vout", "min": 1.0, "max": 2.0}
        self.assertEqual(runner.values_of(c, "vout = 1.5\nVOUT=3e0\n"), [1.5, 3.0])
        self.assertTrue(runner.within(c, 1.5))
        self.assertFalse(runner.within(c, float("nan")))


if __name__ == "__main__":
    unittest.main()
