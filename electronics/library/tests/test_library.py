#!/usr/bin/env python3
"""Checks for a library's generated symbols and footprints (libs' kicad/ library through odw library test).

Usage:
    odw library test --data DIR --out DIR [test_library test_symbols test_footprints ...]   (Python 3.11 or later)

The checks are split by subject: test_library.py (generated files, envelopes, kicad-cli), test_symbols.py and
test_footprints.py, on libcheck.py's readers.

For every part data file in generator/parts/:

- the library files are up to date with the data (kigen.py --check) and every footprint has its
  STEP model;
- the symbol pins (count, numbers and names) match the datasheet's pin table, transcribed
  separately in generator/parts/<key>/pins/<part>.toml (schema checked: datasheet revision, page
  citation, pin number to name), unless the part records sheet_pins = "none: <reason>";
- [part] lifecycle and second_sources (PLIB-003) follow their schema and are
  present on every part that had them when the fields were introduced;
- no product content in the generator data or the parts manifest (BOM lines, product ADRs, the
  T1's use of a part, a BOM's chosen `second_source`, a read of a board's files);
- the symbol's pin numbers match the footprint's numbered copper pads, and the symbol carries the
  Manufacturer, MPN, Datasheet and Footprint fields (PCB-T-05);
- the pads read back from the .kicad_mod file match the transcribed drawing values ([[checks]]);
- the footprint follows the craft standard's footprint rules: courtyard around pads and body
  (KLC F5.3), silk stroke 0.15 mm and 0.15 mm clear of pads (CRAFT-05, CRAFT-07), reference text
  1.0 x 0.15 mm on the silk (CRAFT-02) and ${REFERENCE} on the fab layer (CRAFT-11), a filled
  pin-1 mark next to pin 1 (CRAFT-13: its centre outside the body and nearer to pin 1's land edge
  than to any other land's edge, the craft check's geometry), SMD anchor at the body centroid
  (CRAFT-15);
- every symbol library (kigen.py, bga.py and generic.py output) follows the craft standard's symbol
  rules that a library carries: pin ends on the 2.54 mm grid, 1.27 mm for two-pin discretes
  (CRAFT-122), no hidden pins (CRAFT-125), at most 64 pins per unit (CRAFT-126), reference prefix
  from the KLC set (CRAFT-130), one pin length per symbol, long enough for its longest pin number to
  clear a no-connect flag on the pin end (CRAFT-121: 2.54 mm plus 1.27 mm per character beyond the
  first, at most 7.62 mm); a bad symbol fixture proves each rule fails;
- kicad-cli (KiCad 10) loads, upgrades and plots every footprint and symbol library.

Exit status 0 when every check passes.
"""

from __future__ import annotations

import glob
import os
import subprocess
import tempfile
import unittest

import libenv  # noqa: F401  the library under test (ODAP_LIBRARY_DATA, ODAP_LIBRARY_OUT)
from libcheck import (  # noqa: E402
    KICAD_CLI, PARTS, ROOT, fp_path, generic, kigen,
)


class Generated(unittest.TestCase):
    def test_up_to_date(self):
        self.assertEqual(kigen.main(["--check"]), 0, "run odw library kigen and commit the result")
        self.assertEqual(generic.main(["--check"]), 0, "run odw library generic and commit the result")

    def test_models(self):
        for part in PARTS:
            lib, name = part["part"]["library"], part["footprint"]["name"]
            with self.subTest(part=part["part"]["mpn"]):
                step = os.path.join(ROOT, "3dmodels", lib + ".3dshapes", name + ".step")
                self.assertTrue(os.path.exists(step), "missing %s: run odw library models" % step)
                text = open(fp_path(part)).read()
                self.assertIn("%s.3dshapes/%s.step" % (lib, name), text)


class Envelopes(unittest.TestCase):
    """envelopes.toml: every entry cites its source and has its STEP; bad entries are refused."""

    def test_every_envelope_has_its_step(self):
        for e in kigen.load_envelopes():
            with self.subTest(envelope=e["name"]):
                self.assertTrue(e["cite"].strip())
                step = os.path.join(ROOT, "3dmodels", e["key"] + ".3dshapes", e["name"] + ".step")
                self.assertTrue(os.path.exists(step), "missing %s: run odw library models" % step)

    def test_bad_entries_refused(self):
        import tempfile
        bad = [
            'version = 1\n[[envelope]]\nkey = "x"\nname = "A"\nland = "l"\nboxes = [{ size = [1, 1, 1], at = [0, 0, 0] }]\n',
            'version = 1\n[[envelope]]\nkey = "x"\nname = "A"\nland = "l"\ncite = "c"\nboxes = [{ size = [1, 0, 1], at = [0, 0, 0] }]\n',
            'version = 1\n' + '[[envelope]]\nkey = "x"\nname = "A"\nland = "l"\ncite = "c"\nboxes = [{ size = [1, 1, 1], at = [0, 0, 0] }]\n' * 2,
            'version = 1\n[[envelope]]\nkey = "x"\nname = "A"\nland = "l"\ncite = "c"\nmpns = ["P"]\nboxes = [{ size = [1, 1, 1], at = [0, 0, 0] }]\n',
        ]
        for text in bad:
            with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as fh:
                fh.write(text)
            try:
                with self.assertRaises(ValueError):
                    kigen.load_envelopes(fh.name)
            finally:
                os.unlink(fh.name)


class KicadCli(unittest.TestCase):
    def run_cli(self, *args):
        r = subprocess.run([KICAD_CLI, *args], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def test_footprint_libraries(self):
        for lib in sorted(glob.glob(os.path.join(ROOT, "footprints", "*.pretty"))):
            with self.subTest(lib=os.path.basename(lib)), tempfile.TemporaryDirectory() as tmp:
                self.run_cli("fp", "upgrade", lib, "--output", os.path.join(tmp, "up.pretty"), "--force")
                n = len(glob.glob(os.path.join(lib, "*.kicad_mod")))
                self.assertEqual(len(glob.glob(os.path.join(tmp, "up.pretty", "*.kicad_mod"))), n)
                os.makedirs(os.path.join(tmp, "svg"))
                self.run_cli("fp", "export", "svg", lib, "-o", os.path.join(tmp, "svg"))
                self.assertEqual(len(glob.glob(os.path.join(tmp, "svg", "*.svg"))), n)

    def test_symbol_libraries(self):
        for lib in sorted(glob.glob(os.path.join(ROOT, "symbols", "*.kicad_sym"))):
            with self.subTest(lib=os.path.basename(lib)), tempfile.TemporaryDirectory() as tmp:
                self.run_cli("sym", "upgrade", lib, "--output", os.path.join(tmp, "up.kicad_sym"), "--force")
                os.makedirs(os.path.join(tmp, "svg"))
                self.run_cli("sym", "export", "svg", lib, "-o", os.path.join(tmp, "svg"))
                self.assertTrue(glob.glob(os.path.join(tmp, "svg", "*.svg")))


if __name__ == "__main__":
    unittest.main()
