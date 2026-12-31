#!/usr/bin/env python3
"""Golden tests of odw library on a small fixture of its own (fixtures/library/data: four parts covering units, custom
pads and a mating side, a land with its envelope, a tail, one BGA and the CRAFT limits), with the library each
generator writes from it (fixtures/library/expected). They need no consumer library and no KiCad.

- each generator writes exactly the expected files, byte for byte, into an empty library root;
- --check passes on the expected library and names the file a changed limit makes stale;
- a missing data folder or limits file stops the run; there are no defaults.
"""
from __future__ import annotations

import filecmp
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
LIBRARY = os.path.join(HERE, "..", "library.py")
DATA = os.path.join(HERE, "fixtures", "library", "data")
EXPECTED = os.path.join(HERE, "fixtures", "library", "expected")
RULES = os.path.join(HERE, "..", "..", "craft", "rules.toml")
GENERATORS = ("kigen", "bga", "generic", "fpctail")

# Tests never inherit a hook's GIT_* variables (HL-64).
for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]


def run(*args):
    return subprocess.run([sys.executable, LIBRARY, *args], capture_output=True, text=True)


def files(root):
    return sorted(os.path.relpath(os.path.join(d, f), root) for d, _, fs in os.walk(root) for f in fs)


class Golden(unittest.TestCase):
    def test_every_generator_writes_the_expected_library(self):
        with tempfile.TemporaryDirectory() as out:
            for g in GENERATORS:
                r = run(g, "--data", DATA, "--out", out)
                self.assertEqual(r.returncode, 0, g + ": " + r.stderr)
            self.assertEqual(files(out), files(EXPECTED))
            _, diff, missing = filecmp.cmpfiles(out, EXPECTED, files(EXPECTED), shallow=False)
            self.assertEqual((diff, missing), ([], []))

    def test_check_passes_on_the_expected_library(self):
        for g in GENERATORS:
            r = run(g, "--data", DATA, "--out", EXPECTED, "--check")
            self.assertEqual(r.returncode, 0, g + ": " + r.stdout + r.stderr)

    def _tools_copy(self, d, rules_text=None):
        """library/ and craft/rules.toml copied under d as they sit in tools (rules.toml rewritten to rules_text, or
        left out when rules_text is False); returns the copied library.py."""
        shutil.copytree(os.path.join(HERE, ".."), os.path.join(d, "library"),
                        ignore=shutil.ignore_patterns("tests", "__pycache__"))
        os.makedirs(os.path.join(d, "craft"))
        if rules_text is not False:
            with open(RULES, encoding="utf-8") as fh:
                text = fh.read()
            with open(os.path.join(d, "craft", "rules.toml"), "w", encoding="utf-8") as fh:
                fh.write(text if rules_text is None else rules_text(text))
        return os.path.join(d, "library", "library.py")

    def test_a_changed_limit_makes_the_library_stale(self):
        """The generators draw with tools' own craft/rules.toml, beside them (HL-137)."""
        with tempfile.TemporaryDirectory() as d:
            lib = self._tools_copy(d)
            r = subprocess.run([sys.executable, lib, "kigen", "--data", DATA, "--out", EXPECTED, "--check"],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with tempfile.TemporaryDirectory() as d:
            lib = self._tools_copy(d, lambda t: t.replace("silk_stroke_mm = 0.15", "silk_stroke_mm = 0.12", 1))
            r = subprocess.run([sys.executable, lib, "kigen", "--data", DATA, "--out", EXPECTED, "--check"],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 1)
            self.assertIn("out of date: footprints/texas-instruments.pretty/", r.stdout)

    def test_the_data_needs_no_limits_file(self):
        self.assertFalse(os.path.exists(os.path.join(DATA, "craft-limits.toml")))
        # a consumer's old copy is ignored, whatever it says, until the consumer drops it
        with tempfile.TemporaryDirectory() as d:
            data = os.path.join(d, "data")
            shutil.copytree(DATA, data)
            with open(os.path.join(data, "craft-limits.toml"), "w", encoding="utf-8") as fh:
                fh.write('schema = "opendap.craft-limits/v1"\n[limits]\n"CRAFT-05" = { silk_stroke_mm = 0.12 }\n')
            for g in GENERATORS:
                r = run(g, "--data", data, "--out", EXPECTED, "--check")
                self.assertEqual(r.returncode, 0, g + ": " + r.stdout + r.stderr)

    def test_no_defaults(self):
        r = run("kigen", "--out", EXPECTED, "--check")
        self.assertEqual(r.returncode, 2)
        self.assertIn("error input.missing: --data", r.stderr)
        r = run("generic", "--data", DATA)
        self.assertEqual(r.returncode, 2)
        self.assertIn("error input.missing: --out", r.stderr)
        with tempfile.TemporaryDirectory() as d:
            lib = self._tools_copy(d, False)
            r = subprocess.run([sys.executable, lib, "kigen", "--data", DATA, "--out", EXPECTED, "--check"],
                               capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("rules.toml: cannot read the CRAFT rules", r.stderr)

    def test_a_name_never_writes_outside_the_library(self):
        with tempfile.TemporaryDirectory() as d:
            data, out = os.path.join(d, "data"), os.path.join(d, "out")
            shutil.copytree(DATA, data)
            os.makedirs(out)
            path = os.path.join(data, "parts", "texas-instruments", "TPS3808G01DBVR.toml")
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text.replace('library = "texas-instruments"', 'library = "../../escaped"', 1))
            r = run("kigen", "--data", data, "--out", out)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("outside the library root", r.stderr)
            self.assertFalse(os.path.exists(os.path.join(d, "escaped.kicad_sym")))

    def _broken(self, d, rel, old, new):
        """A copy of the fixture data under d with `old` replaced by `new` in data/rel (or rel written when old is
        None); returns the data folder."""
        data = os.path.join(d, "data")
        shutil.copytree(DATA, data)
        path = os.path.join(data, rel)
        if old is None:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(new)
            return data
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn(old, text)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text.replace(old, new, 1))
        return data

    def test_check_runs_the_data_checks(self):
        """kigen --check refuses data the library tests would refuse, without KiCad (HL-138)."""
        pins = "parts/texas-instruments/pins/TPS3808G01DBVR.toml"
        cases = {
            "pin table cite": (pins, "cite = ", 'cite = "Table 2" #', "cite names no page"),
            "pin table name": (pins, None, None, None),
            "orphan pin table": ("parts/texas-instruments/pins/NOPART.toml", None,
                                 'datasheet_rev = "x"\ncite = "p. 1"\n[pins]\n"1" = "A"\n', "pin table without a part"),
            "part record": ("parts/same-sky/SJ2-35954D-SMT-TR.toml", 'second_sources = [{ part = "SJ2-35894D-SMT-TR" }]',
                            'second_sources = "SJ2-35894D-SMT-TR"', "second_sources: a list"),
            "part lifecycle": ("parts/same-sky/SJ2-35954D-SMT-TR.toml", "lifecycle = ", "# lifecycle = ",
                               "lifecycle: missing"),
            "BGA second sources": ("bga/samsung/KLMAG1JETD-B041.toml", "second_sources = ", "# second_sources = ",
                                   "second_sources: missing"),
            "land": ("lands/abracon/L_Abracon_AOTA-B201610.toml", "polarised = true\n", "", "polarised must be true or false"),
            "record lifecycle": ("records/abracon/AOTA-B201610S3R3-101-T.toml", "lifecycle = ", "# lifecycle = ",
                                 "record: no lifecycle"),
            "record key": ("records/abracon/AOTA-B201610S3R3-101-T.toml", "second_sources = []",
                           'second_sources = []\nsymbol = "X"', "record: keys"),
            "record of a generator part": ("records/same-sky/SJ2-35954D-SMT-TR.toml", None,
                                           '[part]\nmpn = "SJ2-35954D-SMT-TR"\nmanufacturer = "Same Sky"\n'
                                           'lifecycle = { status = "Not stated" }\nsecond_sources = []\n',
                                           "already has generator data"),
        }
        with open(os.path.join(DATA, pins), encoding="utf-8") as fh:
            first = next(line for line in fh.read().splitlines() if line.startswith('"'))
        cases["pin table name"] = (pins, first, first.split(" = ")[0] + ' = "WRONG"', "pin " + first.split(" = ")[0].strip('"'))
        for name, (rel, old, new, expect) in cases.items():
            with self.subTest(case=name), tempfile.TemporaryDirectory() as d:
                data = self._broken(d, rel, old, new)
                r = run("kigen", "--data", data, "--out", EXPECTED, "--check")
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn(expect, r.stdout + r.stderr)

    def test_manifest_product_content(self):
        with tempfile.TemporaryDirectory() as d:
            manifest = os.path.join(d, "manifest.toml")
            with open(manifest, "w", encoding="utf-8") as fh:
                fh.write('[[part]]\nmpn = "TPS3808G01DBVR"\nnote = "supervisor, SOT-23-6"\n')
            r = run("kigen", "--data", DATA, "--out", EXPECTED, "--check", "--manifest", manifest)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            record = os.path.join(d, "record.toml")  # the part record's schema key and ids are not product content
            with open(record, "w", encoding="utf-8") as fh:
                fh.write('schema = "opendap.part/v1"\n\n[[file]]\nid = "texas-instruments/tps3808g01dbvr/datasheet"\n'
                         'mpn = "TPS3808G01DBVR"\nmanufacturer = "Texas Instruments"\nkind = "datasheet"\nurl = ""\n'
                         'redistributable = false\n')
            rr = run("kigen", "--data", DATA, "--out", EXPECTED, "--check", "--manifest", record)
            self.assertEqual((rr.returncode, rr.stdout, rr.stderr), (r.returncode, r.stdout, r.stderr))
            with open(manifest, "a", encoding="utf-8") as fh:
                fh.write('note2 = "the T1 uses it as the reset supervisor"\n')
            r = run("kigen", "--data", DATA, "--out", EXPECTED, "--check", "--manifest", manifest)
            self.assertEqual(r.returncode, 1)
            self.assertIn(manifest + ":4: product content", r.stderr)
            r = run("kigen", "--data", DATA, "--out", EXPECTED, "--check", "--manifest", os.path.join(d, "none.toml"))
            self.assertEqual(r.returncode, 2)
            self.assertIn("--manifest", r.stderr)
            r = run("bga", "--data", DATA, "--out", EXPECTED, "--check", "--manifest", manifest)
            self.assertEqual(r.returncode, 2)
            self.assertIn("--manifest is a kigen option", r.stderr)

    def test_unknown_command(self):
        r = run("render")
        self.assertEqual(r.returncode, 2)
        self.assertIn("unknown command render", r.stderr)


if __name__ == "__main__":
    unittest.main()
