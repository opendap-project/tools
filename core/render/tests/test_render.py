"""Tests for odw render (core/render/): normalisation, manifests, stamps and the check, on a stub adapter without
any CAD program; then the KiCad adapters on tests/fixtures/render/component, the FreeCAD and Blender adapters on
models made at test time (each skipped when its program is missing).

Run from the repository root: python3 -m unittest tests.test_render
"""
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import zlib

# Tests never inherit a hook's GIT_* variables (HL-64): under pre-commit, git exports GIT_DIR, GIT_INDEX_FILE and
# others, and a fixture's git would act on the repository being committed.
for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))  # the tools root (HL-71)
TOOL = os.path.join(ROOT, "core", "render", "__main__.py")
FIXTURE = os.path.join(HERE, "fixtures")
sys.path.insert(0, os.path.join(ROOT, "core", "render"))
sys.path.insert(0, os.path.join(ROOT, "electronics", "render"))
sys.path.insert(0, os.path.join(ROOT, "mechanical", "render"))
sys.path.append(os.path.join(ROOT, "core"))

import cad  # noqa: E402
import core  # noqa: E402
import kicad_render as kicad  # noqa: E402
import normalize  # noqa: E402
import svgpdf  # noqa: E402


def run(*argv, cwd=None):
    return subprocess.run([sys.executable, TOOL, *argv], capture_output=True, text=True, cwd=cwd,
                          stdin=subprocess.DEVNULL, timeout=600)


def png_bytes(w, h, pixel, extra=b""):
    """An 8-bit RGB PNG of one colour, `pixel` a function (x, y) -> (r, g, b)."""
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    raw = b"".join(b"\0" + b"".join(bytes(pixel(x, y)) for x in range(w)) for y in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + extra
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


class Normalize(unittest.TestCase):
    def test_pdf_date_fixed_at_the_same_length(self):
        a = b"1 0 obj\n<< /Producer (KiCad PDF)\n/CreationDate (D:2026:10:29:02:31:25)\n/ModDate (D:20261029)\n>>"
        b = normalize.pdf(a)
        self.assertEqual(len(a), len(b))
        self.assertIn(b"/CreationDate (D:2000:01:01:00:00:00)", b)
        self.assertEqual(normalize.pdf(a.replace(b"02:31:25", b"09:12:00")), b)

    def test_svg_title_date_dropped_and_glyph_paths_merged(self):
        a = ('<title>SVG Image created as x.svg date 2026-10-29T02:31:28 </title>\n'
             '<g class="stroked-text"><desc>1</desc>\n<path d="M1 2\nL3 4\n" />\n<path d="M3 4\nL5 6\n" />\n</g>'
             '<g style="fill:#000">\n<path d="M0 0\nL1 0\nL1 1\nZ" />\n<path d="M2 2\nL3 2\nL3 3\nZ" />\n</g>')
        b = normalize.svg(a.encode()).decode()
        self.assertIn("<title>SVG Image created as x.svg</title>", b)
        self.assertIn('<path d="M1 2 L3 4M3 4 L5 6" />', b)
        self.assertEqual(b.count("<path"), 3)  # filled shapes keep their own paths

    def test_png_drops_time_and_text(self):
        t = struct.pack(">I", 7) + b"tIME" + b"\x07\xea\x0a\x1d\x02\x1f\x19" + b"\0\0\0\0"
        a = png_bytes(2, 2, lambda x, y: (1, 2, 3), extra=t)
        self.assertNotIn(b"tIME", normalize.png(a))
        self.assertEqual(normalize.png(normalize.png(a)), normalize.png(a))

    def test_png_close_within_the_tolerance(self):
        base = png_bytes(100, 100, lambda x, y: (50, 60, 70))
        few = png_bytes(100, 100, lambda x, y: (58, 60, 70) if (x, y) in {(1, 1), (5, 5)} else (50, 60, 70))
        many = png_bytes(100, 100, lambda x, y: (52, 60, 70) if x < 20 else (50, 60, 70))
        strong = png_bytes(100, 100, lambda x, y: (90, 60, 70) if (x, y) == (3, 3) else (50, 60, 70))
        self.assertTrue(normalize.png_close(base, few))       # 2 of 10,000 pixels, by 8
        self.assertFalse(normalize.png_close(base, many))     # 20 % of the pixels
        self.assertFalse(normalize.png_close(base, strong))   # one pixel, by 40
        self.assertFalse(normalize.png_close(base, png_bytes(50, 100, lambda x, y: (50, 60, 70))))

    def test_png_close_channel_limit_is_32(self):
        base = png_bytes(100, 100, lambda x, y: (50, 60, 70))

        def by(d):
            return png_bytes(100, 100, lambda x, y: (50 + d, 60, 70) if (x, y) == (3, 3) else (50, 60, 70))
        self.assertEqual(normalize.PNG_CHANNEL, 32)            # RFC 0021 §5.4
        self.assertTrue(normalize.png_close(base, by(17)))     # the largest difference measured on KiCad 10.0.7
        self.assertTrue(normalize.png_close(base, by(32)))
        self.assertFalse(normalize.png_close(base, by(33)))


class Stub:
    """An adapter without a program: one text output and one PNG, made from the source's bytes."""
    type = "stub"
    extensions = (".txt",)
    defaults = {"views": ["top"]}

    def program(self):
        return ("stub", "1")

    def inputs(self, comp, src):
        return {src["path"]: os.path.join(comp, src["path"])}

    def generate(self, comp, src, work):
        data = open(os.path.join(comp, src["path"]), "rb").read()
        shade = data[0] if data else 0
        out = {"text/%s.txt" % v: data.upper() for v in src["views"]}
        out["render/top.png"] = png_bytes(40, 40, lambda x, y: (shade, 0, 0))
        return out


class Stamps(unittest.TestCase):
    def setUp(self):
        core.ADAPTERS["stub"] = Stub()
        self.tmp = tempfile.mkdtemp()
        self.comp = os.path.join(self.tmp, "comp")
        os.makedirs(os.path.join(self.comp, "src"))
        self.write("src/model.txt", "abc\n")
        self.write("outputs.toml", 'schema = "opendap.outputs/v1"\n[[source]]\ntype = "stub"\npath = "src/model.txt"\n')

    def tearDown(self):
        del core.ADAPTERS["stub"]
        shutil.rmtree(self.tmp)

    def write(self, rel, text):
        with open(os.path.join(self.comp, rel), "w") as fh:
            fh.write(text)

    def verdicts(self):
        return {i: v for i, v, _ in core.check(self.comp)}

    def test_never_generated_fails(self):
        self.assertEqual(self.verdicts(), {"stamp": "fail"})

    def test_update_then_current(self):
        acts = dict(core.update(self.comp, lambda s: None))
        self.assertEqual(acts["model/text/top.txt"], "written")
        self.assertEqual(open(os.path.join(self.comp, "outputs", "model", "text", "top.txt")).read(), "ABC\n")
        self.assertEqual(self.verdicts(), {"current": "pass"})
        again = dict(core.update(self.comp, lambda s: None))
        self.assertEqual(set(again.values()), {"unchanged"})

    def test_dry_run_writes_nothing(self):
        acts = dict(core.update(self.comp, lambda s: None, dry_run=True))
        self.assertEqual(acts["stamp.json"], "written")
        self.assertFalse(os.path.exists(os.path.join(self.comp, "outputs")))

    def test_stale_after_each_kind_of_change(self):
        core.update(self.comp, lambda s: None)
        self.write("src/model.txt", "abd\n")
        self.assertEqual(self.verdicts(), {"model/inputs": "fail"})
        core.update(self.comp, lambda s: None)
        self.write("outputs/model/text/top.txt", "edited\n")
        self.assertEqual(self.verdicts(), {"model/text/top.txt": "fail"})
        core.update(self.comp, lambda s: None)
        self.write("outputs/stray.pdf", "%PDF")
        self.assertEqual(self.verdicts(), {"stray.pdf": "fail"})
        core.update(self.comp, lambda s: None)  # removes the stray file
        self.assertFalse(os.path.exists(os.path.join(self.comp, "outputs", "stray.pdf")))
        self.write("outputs.toml", 'schema = "opendap.outputs/v1"\n[[source]]\ntype = "stub"\npath = "src/model.txt"\n'
                   'views = ["top", "side"]\n')
        self.assertEqual(self.verdicts(), {"model/options": "fail"})
        core.update(self.comp, lambda s: None)
        self.write("outputs/README.md", "# edited\n")
        self.assertEqual(self.verdicts(), {"README.md": "fail"})

    def test_close_render_keeps_the_committed_bytes(self):
        core.update(self.comp, lambda s: None)
        png = os.path.join(self.comp, "outputs", "model", "render", "top.png")
        near = png_bytes(40, 40, lambda x, y: (ord("a") + (4 if (x, y) == (0, 0) else 0), 0, 0))
        with open(png, "wb") as fh:
            fh.write(near)
        core.update(self.comp, lambda s: None)
        self.assertEqual(open(png, "rb").read(), near)
        self.assertEqual(self.verdicts(), {"current": "pass"})

    def test_bad_manifests_are_usage_errors(self):
        cases = {
            'schema = "x"\n': "schema",
            'schema = "opendap.outputs/v1"\n[[source]]\ntype = "nope"\npath = "src/model.txt"\n': "type",
            'schema = "opendap.outputs/v1"\n[[source]]\ntype = "stub"\npath = "../model.txt"\n': "in the component",
            'schema = "opendap.outputs/v1"\n[[source]]\ntype = "stub"\npath = "src/model.txt"\ncolour = 1\n': "unknown keys",
            'schema = "opendap.outputs/v1"\n[[source]]\ntype = "stub"\npath = "src/model.txt"\n'
            '[[source]]\ntype = "stub"\npath = "src/model.txt"\n': "two sources",
            'schema = [\n': "TOML",
        }
        for text, word in cases.items():
            with self.subTest(word=word):
                self.write("outputs.toml", text)
                with self.assertRaises(core.Problem) as e:
                    core.load(self.comp)
                self.assertEqual((e.exception.code, e.exception.status), ("outputs.invalid", 2))
                self.assertIn(word, e.exception.message)

    def test_a_name_is_one_plain_folder(self):
        for name in ("../../escape", "a/b", ".hidden", ""):
            with self.subTest(name=name):
                self.write("outputs.toml", 'schema = "opendap.outputs/v1"\n[[source]]\ntype = "stub"\n'
                           'path = "src/model.txt"\nname = "%s"\n' % name)
                with self.assertRaises(core.Problem) as e:
                    core.load(self.comp)
                self.assertEqual(e.exception.code, "outputs.invalid")

    def test_a_source_linking_out_of_the_component_is_refused(self):
        outside = os.path.join(self.tmp, "secret.txt")
        with open(outside, "w") as fh:
            fh.write("secret\n")
        os.symlink(outside, os.path.join(self.comp, "src", "link.txt"))
        self.write("outputs.toml", 'schema = "opendap.outputs/v1"\n[[source]]\ntype = "stub"\npath = "src/link.txt"\n')
        with self.assertRaises(core.Problem) as e:
            core.load(self.comp)
        self.assertIn("in the component", e.exception.message)

    def test_a_source_has_its_adapters_extension(self):
        """freecadcmd runs a .py it is given: a source goes to its program only with the adapter's extension."""
        self.write("src/evil.py", "print('ran')\n")
        for typ, path in (("stub", "src/evil.py"), ("freecad", "src/evil.py"), ("blender", "src/model.txt"),
                          ("kicad-sch", "src/model.txt")):
            with self.subTest(type=typ):
                self.write("outputs.toml", 'schema = "opendap.outputs/v1"\n[[source]]\ntype = "%s"\npath = "%s"\n'
                           % (typ, path))
                with self.assertRaises(core.Problem) as e:
                    core.load(self.comp)
                self.assertEqual(e.exception.code, "outputs.invalid")

    def test_a_kicad_theme_is_a_json_file_inside_the_component(self):
        self.write("src/board.kicad_sch", "")
        self.write("src/theme.json", "{}")
        outside = os.path.join(self.tmp, "theme.json")
        with open(outside, "w") as fh:
            fh.write("{}")
        os.symlink(outside, os.path.join(self.comp, "src", "link.json"))
        ok = 'schema = "opendap.outputs/v1"\n[[source]]\ntype = "kicad-sch"\npath = "src/board.kicad_sch"\n'
        self.write("outputs.toml", ok + 'kicad_theme = "src/theme.json"\n')
        self.assertEqual(core.load(self.comp)[0]["kicad_theme"], "src/theme.json")
        for theme in (outside, "../theme.json", "src/link.json", "src/model.txt"):
            with self.subTest(theme=theme):
                self.write("outputs.toml", ok + 'kicad_theme = "%s"\n' % theme)
                with self.assertRaises(core.Problem) as e:
                    core.load(self.comp)
                self.assertEqual(e.exception.code, "outputs.invalid")

    def test_a_kicad_theme_may_name_the_libs_release(self):
        """D-LIBS-PIN: "${ODAP_LIBS_DIR}/..." is a theme in the libs checkout (here ODAP_LIBS_DIR alone, no pin)."""
        libs = os.path.join(self.tmp, "libs")
        os.makedirs(os.path.join(libs, "kicad", "colour-themes"))
        with open(os.path.join(libs, "kicad", "colour-themes", "opendap.json"), "w") as fh:
            fh.write("{}")
        self.write("src/board.kicad_sch", "")
        ok = 'schema = "opendap.outputs/v1"\n[[source]]\ntype = "kicad-sch"\npath = "src/board.kicad_sch"\n'
        theme = "${ODAP_LIBS_DIR}/kicad/colour-themes/opendap.json"
        self.write("outputs.toml", ok + 'kicad_theme = "%s"\n' % theme)
        saved = os.environ.get("ODAP_LIBS_DIR")
        self.addCleanup(lambda: os.environ.__setitem__("ODAP_LIBS_DIR", saved) if saved is not None
                        else os.environ.pop("ODAP_LIBS_DIR", None))
        os.environ["ODAP_LIBS_DIR"] = libs
        src = core.load(self.comp)[0]
        self.assertEqual(src["kicad_theme"], theme)
        self.assertEqual(kicad.Sch().inputs(self.comp, src)[theme],
                         os.path.join(libs, "kicad", "colour-themes", "opendap.json"))
        for bad in ("${ODAP_LIBS_DIR}/../theme.json", "${ODAP_LIBS_DIR}/kicad/missing.json", "${OTHER}/theme.json"):
            with self.subTest(theme=bad):
                self.write("outputs.toml", ok + 'kicad_theme = "%s"\n' % bad)
                with self.assertRaises(core.Problem) as e:
                    core.load(self.comp)
                self.assertEqual(e.exception.code, "outputs.invalid")
        del os.environ["ODAP_LIBS_DIR"]
        self.write("outputs.toml", ok + 'kicad_theme = "%s"\n' % theme)
        with self.assertRaises(core.Problem):
            core.load(self.comp)

    def test_drawing_sheet_and_models_resolve_the_libs_variable(self):
        """The drawing sheet and the 3D models may name ${ODAP_LIBS_DIR}, directly or through a text variable;
        the stamp keys keep the variable form, so they name no machine path."""
        libs = os.path.join(self.tmp, "libs")
        saved = os.environ.get("ODAP_LIBS_DIR")
        self.addCleanup(lambda: os.environ.__setitem__("ODAP_LIBS_DIR", saved) if saved is not None
                        else os.environ.pop("ODAP_LIBS_DIR", None))
        os.environ["ODAP_LIBS_DIR"] = libs
        wks = "${ODAP_LIBS_DIR}/kicad/drawing-sheets/opendap.kicad_wks"
        self.write("src/board.kicad_pro", json.dumps({
            "schematic": {"page_layout_descr_file": wks},
            "text_variables": {"OPENDAP_KICAD_3DMODELS": "${ODAP_LIBS_DIR}/kicad/3dmodels"}}))
        self.write("src/board.kicad_sch", "")
        self.write("src/board.kicad_pcb", '(footprint (model "${OPENDAP_KICAD_3DMODELS}/a.3dshapes/a.step"))\n')
        path = os.path.join(self.comp, "src", "board.kicad_sch")
        self.assertEqual(kicad.drawing_sheet(path), os.path.join(libs, "kicad", "drawing-sheets", "opendap.kicad_wks"))
        inputs = kicad.Sch().inputs(self.comp, {"path": "src/board.kicad_sch", "kicad_theme": ""})
        self.assertEqual(inputs[wks], kicad.drawing_sheet(path))
        models = kicad.board_models(os.path.join(self.comp, "src", "board.kicad_pcb"), None)
        self.assertEqual(models, {"${OPENDAP_KICAD_3DMODELS}/a.3dshapes/a.step":
                                  os.path.join(libs, "kicad", "3dmodels", "a.3dshapes", "a.step")})

    def test_links_in_outputs_are_refused_and_nothing_outside_changes(self):
        victim = os.path.join(self.tmp, "victim")
        os.makedirs(victim)
        with open(os.path.join(victim, "keep.txt"), "w") as fh:
            fh.write("keep\n")
        os.symlink(victim, os.path.join(self.comp, "outputs"))
        with self.assertRaises(core.Problem) as e:
            core.update(self.comp, lambda s: None)
        self.assertEqual(e.exception.code, "outputs.unsafe")
        self.assertEqual(os.listdir(victim), ["keep.txt"])
        os.remove(os.path.join(self.comp, "outputs"))
        os.makedirs(os.path.join(self.comp, "outputs"))
        os.symlink(victim, os.path.join(self.comp, "outputs", "model"))
        with self.assertRaises(core.Problem) as e:
            core.update(self.comp, lambda s: None)
        self.assertEqual(e.exception.code, "outputs.unsafe")
        self.assertEqual(os.listdir(victim), ["keep.txt"])

    def test_too_large_is_refused(self):
        old = core.MAX_FILE
        core.MAX_FILE = 3
        try:
            with self.assertRaises(core.Problem) as e:
                core.update(self.comp, lambda s: None)
            self.assertEqual(e.exception.code, "render.too_large")
        finally:
            core.MAX_FILE = old

    def test_components_owner_and_below(self):
        nested = os.path.join(self.tmp, "repo", "a", "b")
        os.makedirs(nested)
        open(os.path.join(self.tmp, "repo", "a", "outputs.toml"), "w").close()
        open(os.path.join(self.tmp, "repo", "c.txt"), "w").close()
        a = os.path.join(self.tmp, "repo", "a")
        self.assertEqual(core.components(nested), [a])                       # the component that holds it
        self.assertEqual(core.components(os.path.join(self.tmp, "repo")), [a])  # below a folder
        self.assertEqual(core.components(os.path.join(a, "gone.kicad_sch")), [a])  # a deleted file
        self.assertEqual(core.components(os.path.join(self.tmp, "repo", "c.txt")), [])


class SheetFiles(unittest.TestCase):
    """KiCad resolves a sheet's Sheetfile against the folder of the sheet that holds it (checked with kicad-cli
    10: the grandchild's parts are in the netlist only when its Sheetfile names it from its parent's folder)."""

    def tree(self, files):
        tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        for rel, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(tmp, rel)), exist_ok=True)
            with open(os.path.join(tmp, rel), "w", encoding="utf-8") as fh:
                fh.write(text)
        return tmp

    def test_nested_sheets_resolve_from_their_parents_folder(self):
        tmp = self.tree({"top.kicad_sch": '(kicad_sch (property "Sheetfile" "io/io.kicad_sch") '
                         '(property "Sheetfile" "power.kicad_sch"))', "power.kicad_sch": "(kicad_sch)",
                         "io/io.kicad_sch": '(kicad_sch (property "Sheetfile" "io-pull.kicad_sch"))',
                         "io/io-pull.kicad_sch": "(kicad_sch)", "io-pull.kicad_sch": "(kicad_sch)"})  # a stray copy
        self.assertEqual(kicad.sheet_files(os.path.join(tmp, "top.kicad_sch")),
                         ["io/io-pull.kicad_sch", "io/io.kicad_sch", "power.kicad_sch", "top.kicad_sch"])

    def test_a_sheet_reached_through_a_link_is_an_unsafe_input(self):
        src = 'schema = "opendap.outputs/v1"\n[[source]]\ntype = "kicad-sch"\npath = "p/top.kicad_sch"\n'
        stamp = json.dumps({"schema": core.STAMP_SCHEMA, "sources": [{"name": "top"}]})  # check reads the inputs
        tmp = self.tree({"outputs.toml": src, "p/top.kicad_pro": "", "p/io/.keep": "", "outputs/stamp.json": stamp,
                         "p/top.kicad_sch": '(kicad_sch (property "Sheetfile" "io/io.kicad_sch"))'})
        os.symlink(os.path.join(tmp, "p", "top.kicad_sch"), os.path.join(tmp, "p", "io", "io.kicad_sch"))
        r = run("check", tmp)
        self.assertEqual((r.returncode, "input.unsafe" in r.stderr, "Traceback" in r.stderr), (2, 1, 0), r.stderr)

class Cli(unittest.TestCase):
    def test_check_with_no_components_passes_as_check_result(self):
        r = run("check", "--json", os.path.join(FIXTURE, "no-components"))
        self.assertEqual(r.returncode, 0, r.stderr)
        doc = json.loads(r.stdout)
        self.assertEqual(doc["schema"], "opendap.check-result/v1")
        self.assertEqual(doc["results"][0]["verdict"], "pass")

    def test_usage_errors_exit_2(self):
        for argv in (["--no-such-flag"], ["frob"], ["list", "--regenerate"], ["check", "--dry-run"]):
            with self.subTest(argv=argv):
                r = run(*argv)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn("error input.invalid", r.stderr)

    def test_list_json_names_the_adapters(self):
        r = run("list", "--json", os.path.join(FIXTURE, "component"))
        self.assertEqual(r.returncode, 0, r.stderr)
        doc = json.loads(r.stdout)
        self.assertEqual(doc["schema"], "opendap.render-list/v1")
        self.assertEqual({a["type"] for a in doc["adapters"]}, {"kicad-sch", "kicad-pcb", "freecad", "blender", "svg"})
        self.assertEqual([s["type"] for s in doc["components"][0]["sources"]], ["kicad-sch", "kicad-pcb"])


def copy_fixture(tmp):
    comp = os.path.join(tmp, "component")
    shutil.copytree(os.path.join(FIXTURE, "component"), comp)
    return comp


def tree(folder):
    out = {}
    for d, _, names in os.walk(folder):
        for n in names:
            p = os.path.join(d, n)
            out[os.path.relpath(p, folder)] = normalize.read_bytes(p)
    return out


@unittest.skipIf(kicad.kicad_cli() is None, "kicad-cli not found")
class KiCad(unittest.TestCase):
    def test_outputs_complete_and_deterministic(self):
        with tempfile.TemporaryDirectory() as t1, tempfile.TemporaryDirectory() as t2:
            a, b = copy_fixture(t1), copy_fixture(t2)
            for comp in (a, b):
                r = run("update", comp)
                self.assertEqual(r.returncode, 0, r.stderr)
            ta, tb = tree(os.path.join(a, "outputs")), tree(os.path.join(b, "outputs"))
            self.assertEqual(sorted(ta), sorted(tb))
            for k in ta:
                if k.endswith(".png"):
                    self.assertTrue(normalize.png_close(ta[k], tb[k]), k)
                else:
                    self.assertEqual(ta[k], tb[k], k)
            for k in ("load-switch/schematic.pdf", "load-switch/schematic/root.svg", "board/pcb/F_Cu.svg",
                      "board/pcb/B_Cu.svg", "board/pcb/F_Silkscreen.svg", "board/render/top.png", "README.md",
                      "stamp.json"):
                self.assertIn(k, ta)
            self.assertNotIn(b"CreationDate (D:2026", ta["load-switch/schematic.pdf"])
            self.assertEqual(run("check", a).returncode, 0)
            stamp = json.loads(ta["stamp.json"])
            self.assertIn("hardware/drawing-sheets/opendap.kicad_wks", stamp["sources"][0]["inputs"])

    def test_regenerate_fails_on_a_difference_from_git(self):
        with tempfile.TemporaryDirectory() as t:
            comp = copy_fixture(t)
            git = lambda *a: subprocess.run(["git", "-C", comp, *a], check=True, capture_output=True)  # noqa: E731
            git("init", "-q")
            self.assertEqual(run("update", comp).returncode, 0)
            git("add", "-A")
            git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "outputs")
            r = run("check", "--regenerate", os.path.join(comp, "hardware", "demo", "board.kicad_pcb"), cwd=comp)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(os.path.join(comp, "outputs.toml"), "a") as fh:
                fh.write('\n[[source]]\ntype = "kicad-pcb"\npath = "hardware/demo/board.kicad_pcb"\nname = "b2"\n'
                         'layers = ["F.Cu"]\nviews = []\n')
            r = run("check", "--regenerate", "outputs.toml", cwd=comp)
            self.assertEqual(r.returncode, 1)
            self.assertIn("commit the regenerated outputs", r.stderr)


@unittest.skipIf(cad.blender() is None, "blender not found")
class Blender(unittest.TestCase):
    def test_views_and_glb_deterministic(self):
        with tempfile.TemporaryDirectory() as t:
            comp = os.path.join(t, "comp")
            os.makedirs(comp)
            blend = os.path.join(comp, "cube.blend")
            subprocess.run([cad.blender(), "--background", "--factory-startup", "--python-expr",
                            "import bpy; bpy.ops.wm.save_as_mainfile(filepath=%r)" % blend],
                           check=True, capture_output=True, stdin=subprocess.DEVNULL, timeout=300)
            with open(os.path.join(comp, "outputs.toml"), "w") as fh:
                fh.write('schema = "opendap.outputs/v1"\n[[source]]\ntype = "blender"\npath = "cube.blend"\n'
                         'views = ["iso"]\nsize = [160, 120]\n')
            self.assertEqual(run("update", comp).returncode, 0)
            first = tree(os.path.join(comp, "outputs"))
            self.assertIn("cube/render/iso.png", first)
            self.assertIn("cube/cube.glb", first)
            os.remove(os.path.join(comp, "outputs", "cube", "cube.glb"))
            self.assertEqual(run("update", comp).returncode, 0)
            self.assertEqual(tree(os.path.join(comp, "outputs"))["cube/cube.glb"], first["cube/cube.glb"])
            self.assertEqual(run("check", comp).returncode, 0)


@unittest.skipIf(cad.freecadcmd() is None, "freecadcmd not found")
class FreeCAD(unittest.TestCase):
    def test_glb_deterministic_and_views_refused(self):
        with tempfile.TemporaryDirectory() as t:
            comp = os.path.join(t, "comp")
            os.makedirs(comp)
            model = os.path.join(comp, "box.FCStd")
            script = os.path.join(t, "make.py")
            with open(script, "w") as fh:
                fh.write("import FreeCAD, Part\nd = FreeCAD.newDocument('box')\n"
                         "d.addObject('Part::Box', 'Box')\nd.recompute()\nd.saveAs(%r)\n" % model)
            subprocess.run([cad.freecadcmd(), script], check=True, capture_output=True, stdin=subprocess.DEVNULL,
                           timeout=300)
            with open(os.path.join(comp, "outputs.toml"), "w") as fh:
                fh.write('schema = "opendap.outputs/v1"\n[[source]]\ntype = "freecad"\npath = "box.FCStd"\n')
            r = run("update", comp)
            self.assertEqual(r.returncode, 0, r.stderr)
            first = tree(os.path.join(comp, "outputs"))["box/box.glb"]
            os.remove(os.path.join(comp, "outputs", "box", "box.glb"))
            self.assertEqual(run("update", comp).returncode, 0)
            self.assertEqual(tree(os.path.join(comp, "outputs"))["box/box.glb"], first)
            with open(os.path.join(comp, "outputs.toml"), "a") as fh:
                fh.write('views = ["top"]\n')
            r = run("check", comp)
            self.assertEqual(r.returncode, 2)
            self.assertIn("freecadcmd has not", r.stderr)


SHEET = ('<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="60mm" viewBox="0 0 100 60">'
         '<rect x="5" y="5" width="90" height="50" fill="none" stroke="#000" stroke-width="0.3"/>'
         '<path d="M10 30 H90" stroke="#000" stroke-width="0.2"/></svg>\n')


class SvgOptions(unittest.TestCase):
    def test_a_svg_source_takes_no_options_and_needs_the_extension(self):
        with tempfile.TemporaryDirectory() as t:
            with open(os.path.join(t, "sheet.svg"), "w") as fh:
                fh.write(SHEET)
            with open(os.path.join(t, "outputs.toml"), "w") as fh:
                fh.write('schema = "opendap.outputs/v1"\n[[source]]\ntype = "svg"\npath = "sheet.svg"\nviews = ["top"]\n')
            r = run("check", t)
            self.assertEqual(r.returncode, 2)
            self.assertIn("unknown keys views", r.stderr)
            with open(os.path.join(t, "outputs.toml"), "w") as fh:
                fh.write('schema = "opendap.outputs/v1"\n[[source]]\ntype = "svg"\npath = "outputs.toml"\n')
            self.assertEqual(run("check", t).returncode, 2)

    def test_pages_must_be_svg_files_inside(self):
        with tempfile.TemporaryDirectory() as t:
            with open(os.path.join(t, "sheet.svg"), "w") as fh:
                fh.write(SHEET)
            for pages, word in (('["missing.svg"]', "no .svg page"), ('[]', "non-empty list"),
                                ('["../x.svg"]', "not a .svg path")):
                with open(os.path.join(t, "outputs.toml"), "w") as fh:
                    fh.write('schema = "opendap.outputs/v1"\n[[source]]\ntype = "svg"\npath = "sheet.svg"\n'
                             'pages = %s\n' % pages)
                r = run("check", t)
                self.assertEqual(r.returncode, 2, pages)
                self.assertIn(word, r.stderr, pages)

    def test_list_names_rsvg_convert(self):
        rows = {t: p for t, p, _ in core.programs()}
        self.assertEqual(rows["svg"], "rsvg-convert")

    def test_a_missing_program_is_unavailable(self):
        with tempfile.TemporaryDirectory() as t:
            with open(os.path.join(t, "sheet.svg"), "w") as fh:
                fh.write(SHEET)
            with open(os.path.join(t, "outputs.toml"), "w") as fh:
                fh.write('schema = "opendap.outputs/v1"\n[[source]]\ntype = "svg"\npath = "sheet.svg"\n')
            r = subprocess.run([sys.executable, TOOL, "update", t], capture_output=True, text=True,
                               env={**os.environ, "ODAP_RSVG_CONVERT": os.path.join(t, "none")})
            self.assertEqual(r.returncode, 1)
            self.assertIn("render.unavailable", r.stderr + r.stdout)


@unittest.skipIf(svgpdf.rsvg_convert() is None, "rsvg-convert not found")
class Svg(unittest.TestCase):
    def test_pdf_deterministic_and_dated_fixed(self):
        with tempfile.TemporaryDirectory() as t:
            comp = os.path.join(t, "comp")
            os.makedirs(os.path.join(comp, "export"))
            with open(os.path.join(comp, "export", "sheet.svg"), "w") as fh:
                fh.write(SHEET)
            with open(os.path.join(comp, "outputs.toml"), "w") as fh:
                fh.write('schema = "opendap.outputs/v1"\n[[source]]\ntype = "svg"\npath = "export/sheet.svg"\n')
            r = run("update", comp)
            self.assertEqual(r.returncode, 0, r.stderr)
            first = tree(os.path.join(comp, "outputs"))
            pdf = first["sheet/sheet.pdf"]
            self.assertTrue(pdf.startswith(b"%PDF-"))
            os.remove(os.path.join(comp, "outputs", "sheet", "sheet.pdf"))
            time.sleep(1.1)              # a clock-stamped PDF would differ a second later
            self.assertEqual(run("update", comp).returncode, 0)
            self.assertEqual(tree(os.path.join(comp, "outputs"))["sheet/sheet.pdf"], pdf)
            self.assertEqual(run("check", comp).returncode, 0)
            stamp = json.load(open(os.path.join(comp, "outputs", "stamp.json")))
            self.assertIn("rsvg-convert", stamp["sources"][0]["programs"])
            with open(os.path.join(comp, "export", "sheet.svg"), "w") as fh:
                fh.write(SHEET.replace("M10 30", "M10 31"))
            self.assertEqual(run("check", comp).returncode, 1)

    def test_pages_make_one_pdf_and_each_page_is_an_input(self):
        with tempfile.TemporaryDirectory() as t:
            comp = os.path.join(t, "comp")
            os.makedirs(os.path.join(comp, "doc"))
            for n in ("p1", "p2", "p3"):
                with open(os.path.join(comp, "doc", n + ".svg"), "w") as fh:
                    fh.write(SHEET.replace("M10 30", "M10 %d" % (30 + len(n))))
            with open(os.path.join(comp, "outputs.toml"), "w") as fh:
                fh.write('schema = "opendap.outputs/v1"\n[[source]]\ntype = "svg"\npath = "doc/p1.svg"\n'
                         'pages = ["doc/p2.svg", "doc/p3.svg"]\nname = "doc"\n')
            self.assertEqual(run("update", comp).returncode, 0)
            pdf = tree(os.path.join(comp, "outputs"))["doc/doc.pdf"]
            if shutil.which("pdfinfo"):      # cairo packs its page objects in compressed streams
                out = os.path.join(t, "doc.pdf")
                with open(out, "wb") as fh:
                    fh.write(pdf)
                info = subprocess.run(["pdfinfo", out], capture_output=True, text=True).stdout
                self.assertRegex(info, r"Pages:\s+3\b")
            self.assertEqual(run("check", comp).returncode, 0)
            with open(os.path.join(comp, "doc", "p3.svg"), "w") as fh:
                fh.write(SHEET)
            self.assertEqual(run("check", comp).returncode, 1)


if __name__ == "__main__":
    unittest.main()
