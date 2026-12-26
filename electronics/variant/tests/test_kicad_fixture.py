"""odw variant with kicad-cli on the fixture project (tests/fixtures/variant/board, built by make_fixture.py):
builds, anchors and every command; skipped when kicad-cli is not installed.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import varianttest  # noqa: F401  (the paths: electronics/variant on sys.path; GIT_* dropped)
from varianttest import ROOT, BOARD, VARIANTS, ENV, HAS_KICAD, run, read, codes

# Tests never inherit a hook's GIT_* variables (HL-64): under pre-commit, git exports GIT_DIR, GIT_INDEX_FILE and
# others, and a fixture's git would act on the repository being committed.
for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]


def tree_hash(folder):
    h = hashlib.sha256()
    for d, _, files in sorted(os.walk(folder)):
        for f in sorted(files):
            p = os.path.join(d, f)
            with open(p, "rb") as fh:
                h.update(os.path.relpath(p, folder).encode() + fh.read())
    return h.hexdigest()


@unittest.skipUnless(HAS_KICAD, "kicad-cli (KiCad 10) not installed")
class KiCadFixture(unittest.TestCase):
    """`apply` on the fixture: one build shared by the tests of this class."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.out = os.path.join(cls.tmp, "variant-b")
        cls.before = tree_hash(BOARD)
        cls.r = run("apply", "variant-b", "--dir", VARIANTS, "--out", cls.out, "--json")
        cls.m = json.loads(cls.r.stdout)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def test_build_passes_and_leaves_the_base_design_alone(self):
        self.assertEqual(self.r.returncode, 0, self.r.stderr)
        self.assertEqual(tree_hash(BOARD), self.before)
        self.assertEqual(self.m["schema"], "opendap.variant-build/v1")
        self.assertEqual((self.m["mode"], self.m["bom"]), ("generated", {"lines": 6, "parts": 7, "dnp": 4,
                                                                         "parity": True}))

    def test_outputs(self):
        paths = {o["path"] for o in self.m["outputs"]}
        for p in ("bom.json", "bom.csv", "bom-kicad.csv", "sch/tiny.pdf", "sch/svg/tiny-Sensor.svg",
                  "pcb/fab-front.pdf", "pcb/fab-back.svg", "pcb/pos.csv", "checks/erc.json", "checks/drc.json",
                  "design/tiny.kicad_sch", "design/sensor/sensor.kicad_sch", "design/tiny.kicad_pcb", "absent-state.json",
                  "software/capabilities.json", "software/devicetree.json", "software/variant.dtso"):
            self.assertIn(p, paths)
        self.assertNotIn("design/tiny.kicad_prl", paths)
        pos = read(os.path.join(self.out, "pcb", "pos.csv"))
        self.assertIn('"R302"', pos)                        # the alternate's twin land is fitted
        self.assertNotIn('"R201"', pos)                     # the dnp block is not placed
        self.assertEqual(json.loads(read(os.path.join(self.out, "design", "tiny.kicad_pro")))["text_variables"]
                         ["VARIANT"], "variant-b")
        inputs = {i["path"] for i in self.m["inputs"]}
        self.assertIn("variants/variant-b.toml", inputs)          # relative to the component, not the repository
        self.assertTrue(self.m["kicad"] and self.m["tool"]["sha256"])

    def test_variant_erc_and_drc(self):
        erc, drc = self.m["checks"]["erc"], self.m["checks"]["drc"]
        self.assertEqual((erc["new_errors"], erc["symbols_removed"]), (0, 4))
        self.assertGreater(erc["removal_artifacts"], 0)     # the sensor's power symbols, left alone
        self.assertEqual(drc["new"], 0)

    def test_absent_state(self):
        rep = json.loads(read(os.path.join(self.out, "absent-state.json")))
        self.assertEqual(rep["schema"], "opendap.variant-absent-state/v1")
        by = {n["net"]: n for n in rep["nets"]}
        self.assertEqual({k: (v["class"], v["expected"], v["declared"]["kind"]) for k, v in by.items()},
                         {"SENSOR_EN": ("single-pin", True, "pull"), "SENSOR_INT": ("defined", True, "pull")})
        self.assertEqual(by["SENSOR_EN"]["declared"]["source"], "sensor/sensor.kicad_sch")   # its path in the project
        self.assertEqual(self.m["absent_state"]["counts"]["unexpected"], 0)
        self.assertNotIn("absent.", " ".join(f["code"] for f in self.m["findings"]))

    def test_software_outputs(self):
        caps = json.loads(read(os.path.join(self.out, "software", "capabilities.json")))
        self.assertEqual((caps["present"], caps["absent"]), (["blk.core", "blk.mem"], ["blk.sensor"]))
        dt = json.loads(read(os.path.join(self.out, "software", "devicetree.json")))
        self.assertEqual(dt["counts"], {"okay": 1, "disabled": 1, "skipped": 1})
        self.assertEqual(self.m["software"], {"present": 2, "absent": 1, "devicetree": dt["counts"]})
        dtso = read(os.path.join(self.out, "software", "variant.dtso"))
        self.assertIn("variants/variant-b.toml", dtso)       # the source named relative to the component
        self.assertNotIn(self.tmp, dtso)

    def test_documents_validate(self):
        if not shutil.which("uv"):
            self.skipTest("uv not found")
        code = ("import json,sys,jsonschema;"
                "jsonschema.Draft202012Validator(json.load(open(sys.argv[1]))).validate(json.load(open(sys.argv[2])))")
        for schema, doc in (("variant-absent-state.schema.json", "absent-state.json"),
                            ("variant-capabilities.schema.json", "software/capabilities.json"),
                            ("variant-devicetree.schema.json", "software/devicetree.json")):
            r = subprocess.run(["uv", "run", "--quiet", "--no-project", "--python", ">=3.11", "--with",
                                "jsonschema>=4.18", "python", "-c", code, os.path.join(ROOT, "schemas", schema),
                                os.path.join(self.out, doc)], capture_output=True, text=True, env=ENV, timeout=300)
            self.assertEqual(r.returncode, 0, (schema, r.stderr))

    def test_undeclared_net_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(BOARD, os.path.join(tmp, "board"))
            sheet = os.path.join(tmp, "board", "hardware", "tiny", "sensor", "sensor.kicad_sch")
            text = read(sheet)
            with open(sheet, "w", encoding="utf-8") as f:
                f.write(text.replace('(table_cell "SENSOR_EN"', '(table_cell "SENSOR_OTHER"'))
            r = run("apply", "variant-b", "--dir", os.path.join(tmp, "board", "variants"), "--out",
                    os.path.join(tmp, "o"), "--no-checks", "--json")
            self.assertEqual(r.returncode, 0, r.stderr)          # a passive pin left alone: a warning
            found = [f for f in json.loads(r.stdout)["findings"] if f["code"].startswith("absent.")]
            self.assertEqual([(f["level"], f["code"]) for f in found], [("warning", "absent.single-pin")])
            self.assertIn("SENSOR_EN", found[0]["message"])

    def test_rebuild_into_a_previous_build_and_refusals(self):
        r = run("apply", "variant-b", "--dir", VARIANTS, "--out", self.out, "--no-checks", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        same = {o["path"]: o["sha256"] for o in json.loads(r.stdout)["outputs"] if not o["path"].startswith("checks")}
        first = {o["path"]: o["sha256"] for o in self.m["outputs"] if not o["path"].startswith("checks")}
        self.assertEqual(same, first)                       # reproducible
        r = run("apply", "variant-b", "--dir", VARIANTS, "--out", os.path.join(BOARD, "hardware", "tiny", "out"))
        self.assertEqual(r.returncode, 2)
        self.assertIn("variant.build_failed", r.stderr)
        busy = os.path.join(self.tmp, "busy")
        os.makedirs(busy)
        open(os.path.join(busy, "keep.txt"), "w").close()
        self.assertEqual(run("apply", "variant-b", "--dir", VARIANTS, "--out", busy).returncode, 2)
        self.assertTrue(os.path.isfile(os.path.join(busy, "keep.txt")))


class Anchor(unittest.TestCase):
    """Manifest paths are relative to the component, whether it is its own repository or a folder of a monorepo."""

    def test_layouts(self):
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import build
        with tempfile.TemporaryDirectory() as tmp:
            own = os.path.join(tmp, "own", "board")              # a repository of its own
            shutil.copytree(BOARD, own)
            os.makedirs(os.path.join(own, ".git"))
            merged = os.path.join(tmp, "mono", "devices", "board")  # a folder of a merged monorepo
            shutil.copytree(BOARD, merged)
            os.makedirs(os.path.join(tmp, "mono", ".git"))
            for root in (own, merged):
                self.assertEqual(build.anchor(os.path.join(root, "variants", "variant-b.toml")), root)
            hw = os.path.join(tmp, "mono", "devices", "t1")      # variants under hardware/
            os.makedirs(os.path.join(hw, "hardware", "variants"))
            self.assertEqual(build.anchor(os.path.join(hw, "hardware", "variants", "x.toml")), hw)
            marked = os.path.join(tmp, "mono", "devices", "marked")  # component.toml wins over the layout
            os.makedirs(os.path.join(marked, "data", "variants"))
            open(os.path.join(marked, "component.toml"), "w").close()
            self.assertEqual(build.anchor(os.path.join(marked, "data", "variants", "x.toml")), marked)

    @unittest.skipUnless(HAS_KICAD, "kicad-cli (KiCad 10) not installed")
    def test_manifest_is_the_same_in_a_merged_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            merged = os.path.join(tmp, "mono", "devices", "board")
            shutil.copytree(BOARD, merged)
            os.makedirs(os.path.join(tmp, "mono", ".git"))
            docs = []
            for vdir in (VARIANTS, os.path.join(merged, "variants")):
                r = run("apply", "variant-b", "--dir", vdir, "--out", os.path.join(tmp, f"o{len(docs)}"),
                        "--no-checks", "--json")
                self.assertEqual(r.returncode, 0, r.stderr)
                docs.append(json.loads(r.stdout))
            self.assertEqual(docs[0]["inputs"], docs[1]["inputs"])
            self.assertIn({"path": "variants/variant-b.toml", "sha256": docs[1]["inputs"][0]["sha256"]},
                          docs[1]["inputs"])
            self.assertTrue(all(i["path"].startswith(("variants/", "blocks/", "hardware/tiny/"))
                                for i in docs[1]["inputs"]))


@unittest.skipUnless(HAS_KICAD, "kicad-cli (KiCad 10) not installed")
class Commands(unittest.TestCase):
    def test_list_and_get(self):
        r = run("list", "--dir", VARIANTS, "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual([(v["name"], v["errors"]) for v in d["variants"]], [("full", 0), ("variant-b", 0)])
        r = run("get", "variant-b", "--dir", VARIANTS, "--json")
        d = json.loads(r.stdout)
        self.assertEqual(d["schema"], "opendap.variant-get/v1")
        old = run("show", "variant-b", "--dir", VARIANTS, "--json")    # hidden alias: same document, a hint
        self.assertEqual((old.returncode, json.loads(old.stdout)), (0, d))
        self.assertIn("'show' is now 'get'", old.stderr)
        self.assertIn("{list,get,diff,bom,apply,check,catalog}", run("--help").stdout)    # show is not listed
        self.assertNotRegex(run("--help").stdout, r"(?m)^\s+show\b")
        self.assertEqual({b["block"]: (b["state"], b["alternate"]) for b in d["blocks"]},
                         {"blk.core": ("fit", None), "blk.sensor": ("dnp", None), "blk.mem": ("alternate", "mem-16")})

    def test_bom(self):
        before = tree_hash(BOARD)
        with tempfile.TemporaryDirectory() as tmp:
            r = run("bom", "variant-b", "--dir", VARIANTS, "--json", "--out", os.path.join(tmp, "bom.csv"))
            self.assertEqual(r.returncode, 0, r.stderr)
            d = json.loads(r.stdout)
            self.assertEqual(d["schema"], "opendap.variant-bom/v1")
            fitted = sorted(ref for ln in d["lines"] if not ln["dnp"] for ref in ln["refs"])
            self.assertEqual(fitted, ["C101", "C102", "R101", "R102", "R103", "R301", "R302"])
            self.assertIn("MEM16-X", read(os.path.join(tmp, "bom.csv")))
        self.assertEqual(tree_hash(BOARD), before)          # reading the schematic writes nothing next to it

    def test_diff(self):
        r = run("diff", "full", "variant-b", "--dir", VARIANTS, "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual([b["block"] for b in d["blocks"]], ["blk.mem", "blk.sensor"])
        self.assertEqual([p["ref"] for p in d["parts"]], ["C201", "R201", "R202", "R203", "R301", "R302"])

    def test_check_proves_reproducibility(self):
        r = run("check", "--dir", VARIANTS, "--no-checks", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        items = json.loads(r.stdout)["variants"]
        self.assertEqual([(v["variant"], v["reproducible"]) for v in items], [("full", True), ("variant-b", True)])
        self.assertEqual([v["absent_state"]["counts"]["expected"] for v in items], [0, 2])
        self.assertEqual([v["absent_state"]["dnp_blocks"] for v in items], [[], ["blk.sensor"]])

    def test_invalid_variant_fails_with_1_and_usage_with_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(BOARD, os.path.join(tmp, "board"))
            path = os.path.join(tmp, "board", "variants", "variant-b.toml")
            with open(path, "a") as f:
                f.write('"blk.nope" = { state = "fit" }\n')
            vdir = os.path.join(tmp, "board", "variants")
            self.assertEqual(run("check", "--dir", vdir, "--no-schematic").returncode, 1)
            r = run("apply", "variant-b", "--dir", vdir, "--out", os.path.join(tmp, "o"), "--json")
            self.assertEqual(r.returncode, 1)
            self.assertIn("block.unknown", codes(json.loads(r.stdout)["findings"]))
            self.assertFalse(os.path.exists(os.path.join(tmp, "o")))
        self.assertEqual(run("get", "nope", "--dir", VARIANTS).returncode, 2)
        self.assertEqual(run("apply", "variant-b", "--dir", VARIANTS).returncode, 2)      # --out is required


if __name__ == "__main__":
    unittest.main()
