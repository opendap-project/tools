"""Tests for the craft rules as data (tools/craft/rules.toml, tools/craft/craftrules.py).

- golden: tests/fixtures/craft-rules/pcb-craft-standard.md is libs' craft standard
  (kicad/docs/specs/pcb-craft-standard.md) with its rule tables between `odw craft rules` markers;
  rendering it from rules.toml changes nothing, and without the markers it is byte-identical to the
  standard at libs 62cacd4; the `odapkit craft rules` markers written before HL-43 are still read;
- limits: a consumer's copy of CRAFT limits (opendap.craft-limits/v1) is checked against rules.toml;
- every limit a check reads is stated in its rule's row, and every rule cites a source cell;
- drift: the board and schematic checks take their limits and levels from rules.toml, and each
  level written in a check equals the data.

Run from the repository root: python3 -m unittest discover tests
"""
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")  # electronics/ (HL-71)
RULES = os.path.join(ROOT, "craft", "rules.toml")
SCHEMA = os.path.join(ROOT, "schemas", "craft-rules.schema.json")
TOOLS_PROJECT = os.path.join(ROOT, "..")  # the tools root's uv project (its engines group)
# The two craft checks, each beside its models (HL-71).
SCRIPTS = {"pcb-craft-check": os.path.join(ROOT, "pcb", "craft", "pcb-craft-check.py"),
           "sch-craft-check": os.path.join(ROOT, "schematic", "craft", "sch-craft-check.py")}
SPEC = os.path.join(HERE, "fixtures", "craft-rules", "pcb-craft-standard.md")
TOOL = os.path.join(ROOT, "bin", "odw-craft")
# sha256 of kicad/docs/specs/pcb-craft-standard.md as libs renders it from this rules file, unmarked (since libs
# d8c9e4d; CRAFT-45's flex via and its 0.125 / 0.275 mm laser since then)
SPEC_SHA256 = "544efed839fbf3460609a421da1f330c698d71083228f4fdab010046b5d1cfb4"

sys.path.insert(0, os.path.join(ROOT, "craft"))
sys.path.insert(0, os.path.join(ROOT, "pcb", "craft"))
sys.path.insert(0, os.path.join(ROOT, "schematic", "craft"))
sys.path.insert(0, os.path.join(ROOT, "..", "core", "kicad"))  # core/kicad: the S-expression model (HL-71)
import craftrules  # noqa: E402

# Tests never inherit a hook's GIT_* variables (HL-64): under pre-commit, git exports GIT_DIR, GIT_INDEX_FILE and
# others, and a fixture's git would act on the repository being committed.
for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]


def load_script(name):
    """A check script as a module. The board check imports pcbnew at load, which only KiCad's Python
    has: a stand-in is enough, as only its module-level constants are read."""
    stub = "pcbnew" not in sys.modules
    if stub:
        sys.modules["pcbnew"] = mock.MagicMock()
    try:
        return _load(name)
    finally:
        if stub:
            del sys.modules["pcbnew"]


def _load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), SCRIPTS[name])
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def unmark(text):
    """The standard without the markers (and the blank line each adds)."""
    text = re.sub(r"<!-- >>> odw craft rules §[0-9.]+:[^\n]*-->\n\n", "", text)
    return text.replace("\n" + craftrules.END + "\n", "")


def spellings(v):
    """How the standard may write a number: 2.0 as 2 or 2.0, 0.3 as 0.3 or 0.30."""
    if isinstance(v, int):
        return {str(v)}
    return {repr(v), "%g" % v, "%.2f" % v}


class Golden(unittest.TestCase):
    def setUp(self):
        with open(SPEC, encoding="utf-8") as fh:
            self.text = fh.read()
        self.rules = craftrules.load()

    def test_render_is_unchanged(self):
        self.assertEqual(craftrules.render(self.text, self.rules), self.text)

    def test_unmarked_is_the_standard(self):
        digest = hashlib.sha256(unmark(self.text).encode("utf-8")).hexdigest()
        self.assertEqual(digest, SPEC_SHA256)

    def test_every_table_is_rendered(self):
        self.assertEqual(self.rules.sections(), ["3", "4", "5", "6", "7", "8", "9.1", "9.2", "9.3", "9.4", "9.5", "9.6", "14"])
        self.assertEqual(len(self.rules.rules), 125)
        self.assertEqual(self.text.count(craftrules.END), 13)

    def test_edited_table_is_caught(self):
        stale = self.text.replace("| CRAFT-08 | Q2 |", "| CRAFT-08 | Q3 |", 1)
        self.assertNotEqual(stale, self.text)
        self.assertEqual(craftrules.render(stale, self.rules), self.text)

    def test_missing_marker_is_an_error(self):
        cut = re.sub(r"<!-- >>> odw craft rules §9\.6:.*?" + re.escape(craftrules.END), "", self.text, flags=re.S)
        with self.assertRaisesRegex(ValueError, "missing §9.6"):
            craftrules.render(cut, self.rules)

    def test_cli_check(self):
        if not shutil.which("python3"):
            self.skipTest("python3 not found")
        ok = subprocess.run([TOOL, "rules", "render", SPEC, "--check"], capture_output=True, text=True)
        self.assertEqual(ok.returncode, 0, ok.stderr)
        with tempfile.TemporaryDirectory() as d:
            stale = os.path.join(d, "spec.md")
            with open(stale, "w", encoding="utf-8") as fh:
                fh.write(self.text.replace("| CRAFT-08 | Q2 |", "| CRAFT-08 | Q3 |", 1))
            bad = subprocess.run([TOOL, "rules", "render", stale, "--check"], capture_output=True, text=True)
            self.assertEqual(bad.returncode, 1)
            self.assertIn("not current", bad.stderr)
            fix = subprocess.run([TOOL, "rules", "render", stale], capture_output=True, text=True)
            self.assertEqual(fix.returncode, 0, fix.stderr)
            with open(stale, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), self.text)


def old_markers(text):
    """The standard with the markers written before HL-43 (odapkit, toolkit-hardware)."""
    text = re.sub(r"<!-- >>> odw craft rules (§[0-9.]+):[^\n]*-->",
                  r"<!-- >>> odapkit craft rules \1: rendered from toolkit-hardware tools/craft/rules.toml; edit it, not this table -->",
                  text)
    return text.replace(craftrules.END, "<!-- <<< odapkit craft rules -->")


class Markers(unittest.TestCase):
    def setUp(self):
        with open(SPEC, encoding="utf-8") as fh:
            self.text = fh.read()
        self.rules = craftrules.load()

    def test_markers_name_odw_and_the_tools_file(self):
        self.assertEqual(craftrules.BEGIN.format(section="3"), "<!-- >>> odw craft rules §3: rendered from tools "
                         "electronics/craft/rules.toml; edit it, not this table -->")
        self.assertEqual(craftrules.END, "<!-- <<< odw craft rules -->")
        self.assertNotIn("odapkit", self.text)

    def test_old_markers_are_read_and_rewritten(self):
        old = old_markers(self.text)
        self.assertEqual(old.count("<!-- <<< odapkit craft rules -->"), 13)
        self.assertEqual(craftrules.render(old, self.rules), self.text)


def limits_file(d, body, schema="opendap.craft-limits/v1"):
    path = os.path.join(d, "craft-limits.toml")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(f'schema = "{schema}"\n\n[limits]\n' + body)
    return path


GOOD_LIMITS = ('"CRAFT-02" = { text_set_mm = [[0.8, 0.15], [1.0, 0.15], [1.6, 0.24], [2.0, 0.3]] }\n'
               '"CRAFT-05" = { silk_stroke_mm = 0.15 }\n"CRAFT-126" = { unit_pins_max = 64 }\n')


class Limits(unittest.TestCase):
    """A consumer's copy of CRAFT limits (opendap.craft-limits/v1) against the rules data: `odw craft rules limits`,
    run by hand (the library generators read rules.toml itself since HL-137)."""

    def setUp(self):
        self.rules = craftrules.load()

    def check(self, body, schema="opendap.craft-limits/v1"):
        with tempfile.TemporaryDirectory() as d:
            return craftrules.limit_mismatches(craftrules._read_toml(limits_file(d, body, schema)), self.rules)

    def test_a_faithful_copy_passes(self):
        self.assertEqual(self.check(GOOD_LIMITS), [])

    def test_a_different_value_names_the_rule_and_the_limit(self):
        self.assertEqual(self.check('"CRAFT-05" = { silk_stroke_mm = 0.2 }\n'),
                         ["CRAFT-05 silk_stroke_mm: 0.2, rules.toml 0.15"])

    def test_an_unknown_rule_or_limit_is_a_mismatch(self):
        self.assertEqual(self.check('"CRAFT-999" = { x = 1 }\n"CRAFT-05" = { silk_mm = 0.15 }\n'),
                         ["CRAFT-999: no such rule in rules.toml", "CRAFT-05 silk_mm: not a limit of the rule in rules.toml"])

    def test_a_list_limit_compares_whole(self):
        got = self.check('"CRAFT-02" = { text_set_mm = [[0.8, 0.15], [1.0, 0.15]] }\n')
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0].startswith("CRAFT-02 text_set_mm: "), got)

    def test_wrong_schema(self):
        with self.assertRaisesRegex(ValueError, "opendap.craft-limits/v1"):
            self.check(GOOD_LIMITS, schema="opendap.other/v1")

    def test_cli(self):
        with tempfile.TemporaryDirectory() as d:
            ok = subprocess.run([TOOL, "rules", "limits", limits_file(d, GOOD_LIMITS), "--json"],
                                capture_output=True, text=True)
            self.assertEqual(ok.returncode, 0, ok.stderr)
            self.assertEqual(json.loads(ok.stdout), {"schema": "opendap.craft-limits-check/v1",
                                                     "file": os.path.join(d, "craft-limits.toml"),
                                                     "current": True, "mismatches": []})
            bad = subprocess.run([TOOL, "rules", "limits", limits_file(d, '"CRAFT-05" = { silk_stroke_mm = 0.2 }\n')],
                                 capture_output=True, text=True)
            self.assertEqual(bad.returncode, 1)
            self.assertIn("CRAFT-05 silk_stroke_mm: 0.2, rules.toml 0.15", bad.stderr)
            usage = subprocess.run([TOOL, "rules", "limits"], capture_output=True, text=True)
            self.assertEqual(usage.returncode, 2)


class Data(unittest.TestCase):
    def setUp(self):
        self.rules = craftrules.load()

    def test_schema(self):
        if not shutil.which("uv"):
            self.skipTest("uv not found")
        code = ("import json,sys,tomllib,jsonschema;"
                "jsonschema.Draft202012Validator(json.load(open(sys.argv[1]))).validate(tomllib.load(open(sys.argv[2],'rb')))")
        # jsonschema from the tools root's environment (pyproject.toml, uv.lock, engines group).
        res = subprocess.run(["uv", "run", "--quiet", "--locked", "--group", "engines", "--project", TOOLS_PROJECT,
                              "python", "-c", code, SCHEMA, RULES], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_limits_are_stated_in_their_row(self):
        for r in self.rules.rules:
            text = r["rule"] + " " + r["value"]
            for key, v in r.get("limits", {}).items():
                items = v if isinstance(v, list) else [v]
                flat = [x for i in items for x in (i if isinstance(i, list) else [i])]
                for x in flat:
                    with self.subTest(rule=r["id"], limit=key, value=x):
                        if isinstance(x, str):
                            self.assertIn(x, text)
                        else:
                            self.assertTrue(any(re.search(r"(?<![0-9.])" + re.escape(s) + r"(?![0-9])", text) for s in spellings(x)),
                                            f"{r['id']} {key}={x} not in its row")

    def test_ids_unique_and_sourced(self):
        ids = [r["id"] for r in self.rules.rules]
        self.assertEqual(len(ids), len(set(ids)))
        for r in self.rules.rules:
            self.assertTrue(r["source"].strip(), r["id"])


class Drift(unittest.TestCase):
    """The checks read rules.toml; nothing in them restates a level or a limit differently."""

    @classmethod
    def setUpClass(cls):
        cls.rules = craftrules.load()
        cls.pcb = load_script("pcb-craft-check")
        cls.sch = load_script("sch-craft-check")

    def test_pcb_limits(self):
        r, m = self.rules, self.pcb
        self.assertEqual(m.LEVELS, r.levels)
        self.assertEqual(m.SPEC, r.spec)
        self.assertEqual(m.GRID, r.limit("CRAFT-30", "placement_grid_mm"))
        self.assertEqual(m.TEXT_SET, tuple(tuple(p) for p in r.limit("CRAFT-02", "text_set_mm")))
        self.assertEqual(m.SILK_EDGE, r.limit("CRAFT-08", "silk_to_edge_mm"))
        self.assertEqual(m.REF_NEAR, r.limit("CRAFT-12", "reference_to_courtyard_max_mm"))
        self.assertEqual(m.MAX_DRILLS, r.limit("CRAFT-46", "drill_sizes_max"))
        self.assertEqual(m.ZONE_MIN_WIDTH, r.limit("CRAFT-50", "zone_min_width_mm"))
        self.assertEqual(m.HOLDER, r.limit("CRAFT-21", "holder"))
        self.assertEqual(m.HOLDER, r.limit("CRAFT-24", "company"))
        self.assertEqual(m.LICENCES, tuple(r.limit("CRAFT-21", "licences")))

    def test_sch_limits(self):
        r, m = self.rules, self.sch
        self.assertEqual(m.LEVELS, r.levels)
        self.assertEqual(m.SPEC, r.spec)
        self.assertEqual(m.GRID, r.limit("CRAFT-86", "grid_mm"))
        self.assertEqual(m.TWO_PIN_GRID, r.limit("CRAFT-122", "two_pin_grid_mm"))
        self.assertEqual(m.PIN_GRID, r.limit("CRAFT-122", "pin_grid_mm"))
        self.assertEqual(m.PIN_LENGTHS, (2.54, 3.81, 5.08, 6.35, 7.62))
        self.assertEqual(m.TEXT_SIZES, tuple(r.limit("CRAFT-173", "text_sizes_mm")))
        self.assertEqual(m.SYM_TEXT, r.limit("CRAFT-129", "text_mm"))
        self.assertEqual(m.SYM_TEXT_MIN, r.limit("CRAFT-129", "small_text_min_mm"))
        self.assertEqual(m.BODY_STROKE, r.limit("CRAFT-128", "body_stroke_mm"))
        self.assertEqual(m.UNIT_MAX_PINS, r.limit("CRAFT-126", "unit_pins_max"))
        self.assertEqual(m.HOLDER, r.limit("CRAFT-80", "company"))
        self.assertEqual(m.LICENCES, tuple(r.limit("CRAFT-101", "licences")))

    def test_no_restated_limits(self):
        """The constants are read from the data, never written as literals."""
        names = ("GRID", "PIN_GRID", "TWO_PIN_GRID", "PIN_LENGTHS", "TEXT_SIZES", "SYM_TEXT", "SYM_TEXT_MIN", "BODY_STROKE",
                 "UNIT_MAX_PINS", "TEXT_SET", "SILK_EDGE", "REF_NEAR", "MAX_DRILLS", "ZONE_MIN_WIDTH",
                 "HOLDER", "LICENCES", "LEVELS", "SPEC")
        for script in ("pcb-craft-check", "sch-craft-check"):
            with open(SCRIPTS[script], encoding="utf-8") as fh:
                src = fh.read()
            for n in names:
                for m in re.finditer(r"^%s = (.*)$" % n, src, re.M):
                    with self.subTest(script=script, name=n):
                        self.assertIn("RULES", m.group(1), f"{script}: {n} = {m.group(1)}")

    def test_levels_in_checks_match(self):
        # every module of the two checks' folders: the scripts and their check families (HL-127, HL-128)
        seen = 0
        for script in ("pcb-craft-check", "sch-craft-check"):
            folder = os.path.dirname(SCRIPTS[script])
            for name in sorted(n for n in os.listdir(folder) if n.endswith(".py")):
                with open(os.path.join(folder, name), encoding="utf-8") as fh:
                    src = fh.read()
                for m in re.finditer(r'"(CRAFT-[0-9]+)", "(Q[0-9])"', src):
                    seen += 1
                    with self.subTest(module=name, rule=m.group(1)):
                        self.assertEqual(m.group(2), self.rules.level(m.group(1)))
        self.assertGreater(seen, 85)

    def test_levels_in_sch_tests_match(self):
        sch = load_test("test_craft_sch")
        for table in (sch.SCHEMATIC, sch.SYMBOL):
            for rid, lv in table.items():
                with self.subTest(rule=rid):
                    self.assertEqual(lv, self.rules.level(rid))


def load_test(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, "schematic", "craft", "tests", name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


if __name__ == "__main__":
    unittest.main()
