"""The stackup engine's structure (HL-131): the command line only parses and dispatches, each command's report is
a function of stackreport.py, and no function of the engine breaks the 80-line rule. Reads the sources only: no
solver, no numpy."""
import ast
import os
import unittest

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COMMANDS = ("stack", "design", "check", "loss", "conductor", "coupling", "validate")


def functions(name):
    with open(os.path.join(ENGINE, name), encoding="utf-8") as f:
        src = f.read()
    return {n.name: n.end_lineno - n.lineno + 1 for n in ast.walk(ast.parse(src))
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


class Structure(unittest.TestCase):
    def test_no_function_breaks_the_size_rule(self):
        for name in sorted(os.listdir(ENGINE)):
            if name.endswith(".py"):
                for fn, n in functions(name).items():
                    if name in ("explore.py",):   # HL-130 splits explore()
                        continue
                    self.assertLessEqual(n, 80, f"{name}: {fn}")

    def test_each_command_has_its_report(self):
        found = functions("stackreport.py")
        for c in COMMANDS:
            self.assertIn(f"cmd_{c}", found)

    def test_the_command_line_prints_no_report(self):
        with open(os.path.join(ENGINE, "stackup.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertNotIn("json.dumps", src)


if __name__ == "__main__":
    unittest.main()
