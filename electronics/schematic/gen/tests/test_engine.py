"""The schematic engine on the fixture board (fixtures/board: board.py, the plugin, and hardware/fixture-board/,
its schematic.toml and committed outputs): `generate --check` finds every output current, a run writes the same
bytes as committed, a nested sheet carries the bus alias, and the configuration is the only board input.

Regenerate the fixture's outputs after a deliberate change, and review their diff:
    python3 generate.py generate tests/fixtures/board/hardware/fixture-board/schematic.toml
"""

import contextlib
import io
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
GEN = os.path.dirname(HERE)
sys.path.insert(0, os.path.dirname(GEN))       # electronics/schematic: the gen package
sys.path.insert(0, GEN)
for _k in [k for k in os.environ if k.startswith("GIT_")]:   # tests never inherit a hook's GIT_* (HL-64)
    del os.environ[_k]

import generate  # noqa: E402
from gen import config, files, library, sx  # noqa: E402

BOARD = os.path.join(HERE, "fixtures", "board")
CONFIG = os.path.join(BOARD, "hardware", "fixture-board", "schematic.toml")
OUTPUTS = ["../lib/symbols/Fixture_Local.kicad_sym", "fixture-board.kicad_sch", "power.kicad_sch", "io/io.kicad_sch",
           "io/io-pull.kicad_sch", "fixture-board.kicad_pro", "sym-lib-table", "fp-lib-table"]


def run(*args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        status = generate.main(list(args))
    return status, out.getvalue()


def run_flat():
    """The fixture drawn flat (options.flat in a scratch copy of its configuration): {sheet file: text}."""
    import shutil
    import subprocess
    import tempfile
    tmp = os.path.realpath(tempfile.mkdtemp())
    try:
        subprocess.run(["git", "init", "-q", tmp], check=True, capture_output=True)
        board = os.path.join(tmp, "board")
        shutil.copytree(BOARD, board, ignore=shutil.ignore_patterns("__pycache__"))
        cfg = os.path.join(board, "hardware", "fixture-board", "schematic.toml")
        with open(cfg, "a", encoding="utf-8") as fh:
            fh.write("\n[options]\nflat = true\n")
        status, out = run("generate", cfg)
        assert status == 0, out
        folder = os.path.dirname(cfg)
        return {f: open(os.path.join(folder, f), encoding="utf-8").read()
                for f in ("fixture-board.kicad_sch", "power.kicad_sch", "io.kicad_sch", "io-pull.kicad_sch")}
    finally:
        shutil.rmtree(tmp)


def setup_fixture():
    """The fixture's configuration loaded, as a generate run leaves it (for the unit tests below)."""
    status, out = run("generate", CONFIG, "--check", "--json")
    assert status == 0, out


def kicad_cli():
    sys.path.insert(0, os.path.join(GEN, "..", "..", "..", "core", "kicad"))
    try:
        import kicadcli
        return kicadcli.cli()
    except Exception:                           # noqa: BLE001 no KiCad: the test is skipped
        return None
    finally:
        sys.path.pop(0)


class KiCadReadsTheFolders(unittest.TestCase):
    @unittest.skipUnless(kicad_cli(), "kicad-cli (KiCad 10) not installed")
    def test_every_sheet_and_part_in_the_netlist(self):
        # KiCad resolves each Sheetfile against the folder of the sheet that holds it: the sub-sheet in io/ is read
        import subprocess
        import tempfile
        import xml.etree.ElementTree as ET
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "n.xml")
            subprocess.run([kicad_cli(), "sch", "export", "netlist", "--format", "kicadxml", "-o", out,
                            os.path.join(os.path.dirname(CONFIG), "fixture-board.kicad_sch")],
                           check=True, capture_output=True, timeout=120)
            root = ET.parse(out).getroot()
        sheets = sorted(c.find("sheetpath").get("names") for c in root.iter("comp"))
        self.assertIn("/IO/IO pull-up/", sheets)
        self.assertEqual(len(sheets), 11)


class Golden(unittest.TestCase):
    def test_check_finds_every_output_current(self):
        status, out = run("generate", CONFIG, "--check", "--json")
        res = json.loads(out)
        self.assertEqual(status, 0, res)
        self.assertEqual(res["written"], OUTPUTS)
        self.assertEqual((res["zones"], res["differs"]), ([], []))

    def test_a_run_writes_the_committed_bytes(self):
        before = {}
        folder = os.path.dirname(CONFIG)
        for rel in OUTPUTS:
            with open(os.path.join(folder, rel), "rb") as fh:
                before[rel] = fh.read()
        try:
            self.assertEqual(run("generate", CONFIG)[0], 0)
            for rel in OUTPUTS:
                with open(os.path.join(folder, rel), "rb") as fh:
                    self.assertEqual(fh.read(), before[rel], rel)
        finally:
            for rel, data in before.items():
                with open(os.path.join(folder, rel), "wb") as fh:
                    fh.write(data)

    def test_nested_sheet_carries_the_bus_alias(self):
        folder = os.path.dirname(CONFIG)
        with open(os.path.join(folder, "io", "io.kicad_sch"), encoding="utf-8") as fh:
            io_ = fh.read()
        with open(os.path.join(folder, "io", "io-pull.kicad_sch"), encoding="utf-8") as fh:
            pull = fh.read()
        self.assertIn('(property "Sheetfile" "io-pull.kicad_sch"', io_)
        self.assertIn('(pin "{CTRL}" bidirectional', io_)
        self.assertIn('(hierarchical_label "{CTRL}"', pull)
        self.assertIn('"Value" "100 nF"', pull)           # the catalog's compaction

    def test_a_block_folder_names_its_sheets_from_their_parent_and_keeps_their_uuids(self):
        # KiCad resolves a Sheetfile against the folder of the sheet that holds it: the root names io/io.kicad_sch,
        # io.kicad_sch names its sibling io-pull.kicad_sch. Uuids derive from the file's name, not its folder, so
        # moving a block into a folder changes only where its files are and the Sheetfile that points at them.
        folder = os.path.dirname(CONFIG)
        nested = {r: open(os.path.join(folder, r), encoding="utf-8").read() for r in OUTPUTS if r.endswith(".kicad_sch")}
        self.assertIn('(property "Sheetfile" "io/io.kicad_sch"', nested["fixture-board.kicad_sch"])
        self.assertIn('(property "Sheetfile" "io-pull.kicad_sch"', nested["io/io.kicad_sch"])
        flat = run_flat()
        self.assertEqual(nested["io/io.kicad_sch"], flat["io.kicad_sch"])
        self.assertEqual(nested["io/io-pull.kicad_sch"], flat["io-pull.kicad_sch"])
        self.assertEqual(nested["power.kicad_sch"], flat["power.kicad_sch"])
        a, b = nested["fixture-board.kicad_sch"].splitlines(), flat["fixture-board.kicad_sch"].splitlines()
        self.assertEqual(len(a), len(b))
        diff = [(x, y) for x, y in zip(a, b) if x != y]
        self.assertEqual([(x.strip()[:36], y.strip()[:36]) for x, y in diff],
                         [('(property "Sheetfile" "io/io.kicad_s', '(property "Sheetfile" "io.kicad_sch"')])

    def test_two_sheets_with_one_file_name_are_refused(self):
        setup_fixture()
        from gen import hierarchy
        proj = hierarchy.Project()
        proj.sheet("a/x.kicad_sch", "blk.a", "A", "a")
        with self.assertRaises(SystemExit):
            proj.sheet("b/x.kicad_sch", "blk.b", "B", "b")


    def test_a_column_leaves_room_for_the_file_name_under_its_symbol(self):
        # KiCad prints "File: <Sheetfile>" under a sheet symbol, from its left edge: with a block's folder in it
        # the line outgrows a narrow box, and the next column starts after it
        setup_fixture()
        from gen import hierarchy, layout
        from gen.grid import FILE_CHAR
        proj = hierarchy.Project()
        root = proj.sheet("top.kicad_sch", "root", "Top", "t", "A3")
        a = proj.sheet("a-block-folder/a-block.kicad_sch", "blk.a-block", "A", "a")
        b = proj.sheet("b.kicad_sch", "blk.b", "B", "b")
        for s in (a, b):
            cs = root.child(s, 0, 0, w=25.4)
            cs.h, cs.ext = 10.16, {"left": 0.0, "right": 0.0, "top": 0.0}
        layout.layout_rows(root, [("Row", [a, b])])
        ca, cb = root.children
        self.assertEqual(ca.sheet.sheetfile(), "a-block-folder/a-block.kicad_sch")
        self.assertGreaterEqual(cb.x, ca.x + len("File: a-block-folder/a-block.kicad_sch") * FILE_CHAR + 1.27)


class Configuration(unittest.TestCase):
    def test_unconfigured_engine_refuses(self):
        saved = config._current
        config._current = None
        try:
            with self.assertRaises(RuntimeError):
                config.get()
        finally:
            config._current = saved

    def test_libraries_in_table_order(self):
        setup_fixture()
        self.assertEqual(list(library.LIBS), ["opendap-fixture", "Fixture_Local", "Device", "power"])
        self.assertEqual([k for _, k in library.LIBS.values()], ["opendap", "local", "stock", "stock"])

    def test_project_file_keeps_the_text_variables_order(self):
        setup_fixture()
        pro = files.project_file([], [], "wks", None, {"B": "2", "A": "1"}, {"unconnected_items": "warning"})
        self.assertLess(pro.index('"B": "2"'), pro.index('"A": "1"'))
        self.assertIn('"filename": "fixture-board.kicad_pro"', pro)
        self.assertIn('"unconnected_items": "warning"', pro)

    def test_unknown_netclass_pattern_refused(self):
        with self.assertRaises(SystemExit):
            files.netclasses(os.path.join(BOARD, "hardware", "netclasses.toml"), {"Nope": ["X"]})


class Formatting(unittest.TestCase):
    def test_numbers_and_strings(self):
        self.assertEqual([sx.n(0), sx.n(-0.0), sx.n(2.0), sx.n(1.27), sx.n(1.000049)], ["0", "0", "2", "1.27", "1"])
        self.assertEqual(sx.q('a "b"\\\n'), '"a \\"b\\"\\\\\\n"')

    def test_reader_round_trip(self):
        node = sx.parse('(symbol "R" (property "Value" "a \\"q\\"") (pin "1"))')
        self.assertEqual(sx.val(node, "property"), "Value")
        self.assertEqual(sx.kid(node, "property")[2], 'a "q"')
        self.assertEqual(len(sx.kids(node, "pin")), 1)


if __name__ == "__main__":
    unittest.main()
