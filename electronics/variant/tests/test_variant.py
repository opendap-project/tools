"""odw variant: variant validation, the JSON Schemas on the fixtures and the Markdown catalog reader.
"""
import os
import shutil
import subprocess
import tempfile
import unittest

import varianttest  # noqa: F401  (the paths: electronics/variant on sys.path; GIT_* dropped)
from varianttest import ROOT, FIX, BOARD, VARIANTS, ENV, read, codes
import catalog  # noqa: E402
import variantfile  # noqa: E402

# Tests never inherit a hook's GIT_* variables (HL-64): under pre-commit, git exports GIT_DIR, GIT_INDEX_FILE and
# others, and a fixture's git would act on the repository being committed.
for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]


class Variants(unittest.TestCase):
    """Validation of opendap.board-variant/v1 against a block-record catalog."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        shutil.copytree(os.path.join(BOARD, "blocks"), os.path.join(self.tmp, "blocks"))
        os.makedirs(os.path.join(self.tmp, "variants"))
        self.base = read(os.path.join(VARIANTS, "variant-b.toml"))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def check(self, text, name="variant-b"):
        path = os.path.join(self.tmp, "variants", f"{name}.toml")
        with open(path, "w") as f:
            f.write(text)
        v = variantfile.load(path)
        return variantfile.validate(v, catalog.load(v.catalog_path()))

    def test_fixture_variants_are_valid(self):
        for name in ("full", "variant-b"):
            v = variantfile.load(os.path.join(VARIANTS, f"{name}.toml"))
            self.assertEqual(variantfile.validate(v, catalog.load(v.catalog_path())), [], name)

    def test_every_rule_has_its_code(self):
        cases = [
            (self.base.replace('"blk.core" = { state = "fit" }\n', ""), "block.missing"),
            (self.base + '"blk.nope" = { state = "fit" }\n', "block.unknown"),
            (self.base + '"blk.radio" = { state = "fit" }\n', "block.removed"),
            (self.base.replace('target_level = "Q1"', 'target_level = "Q1"\ncolour = "red"'), "variant.field-unknown"),
            (self.base.replace('{ state = "fit" }', '{ state = "fit", colour = "red" }'), "variant.field-unknown"),
            (self.base.replace('"blk.core" = { state = "fit" }', '"blk.core" = { state = "maybe" }'), "block.state"),
            (self.base.replace('"blk.core" = { state = "fit" }',
                               '"blk.core" = { state = "alternate", alternate = "x" }'), "alternate.not-allowed"),
            (self.base.replace('alternate = "mem-16"', 'alternate = "mem-8"'), "alternate.unknown"),
            (self.base.replace('alternate = "mem-16", ', ""), "alternate.missing"),
            (self.base.replace('"blk.core" = { state = "fit" }', '"blk.core" = { state = "fit", alternate = "x" }'),
             "alternate.unexpected"),
            (self.base.replace("capacity_gb = 16", "speed = 3"), "param.undeclared"),
            (self.base.replace('status = "proposed"', 'status = "accepted"').replace(
                'note = "fixture: the should block left off"', 'open = "undecided"'), "open.accepted"),
            (self.base.replace('"blk.mem" = { state = "alternate", alternate = "mem-16", params = { capacity_gb = 16 } }',
                               '"blk.mem" = { state = "dnp" }'), "promise.unmet"),
            (self.base.replace('name = "variant-b"', 'name = "other"'), "variant.name"),
            (self.base.replace("board-variant/v1", "board-variant/v9"), "variant.schema"),
            (self.base.replace('links = "zero-ohm"', 'links = "wire"'), "variant.instrumentation"),
            (self.base.replace('promise = ["FIX-001", "FIX-003"]', 'promise = ["nope"]'), "variant.promise"),
            (self.base.replace('target_level = "Q1"\n', ""), "variant.field-missing"),
        ]
        for text, code in cases:
            with self.subTest(code=code):
                self.assertIn(code, codes(self.check(text), "error"))

    def test_dnp_in_a_full_variant_is_a_warning(self):
        text = read(os.path.join(VARIANTS, "full.toml")).replace(
            '"blk.sensor" = { state = "fit" }', '"blk.sensor" = { state = "dnp" }')
        found = self.check(text, "full")
        self.assertEqual(codes(found, "warning"), ["variant.full-dnp"])
        self.assertEqual(codes(found, "error"), [])

    def test_record_absent_state_and_software(self):
        cat = catalog.load(os.path.join(BOARD, "blocks"))
        self.assertEqual(cat.findings, [])
        self.assertEqual(cat.blocks["blk.sensor"].absent_text, "The bus keeps its pull-up on blk.core")
        self.assertEqual(cat.blocks["blk.mem"].absent_nets, [(["MEM_*"], "Not applicable: never omitted (FIX-001)",
                                                              "blocks/mem.toml")])
        self.assertEqual(cat.blocks["blk.sensor"].software["devicetree"], "sensor0")
        for bad, code in (('software = "x"\nsoftware2 = 1\n', "catalog.field-unknown"),
                          ('software = { devicetree = 3 }\n', "catalog.software"),
                          ('software = { colour = "red" }\n', "catalog.software"),
                          ('absent_state = [{ state = "x" }]\n', "catalog.absent-state"),
                          ('absent_state = 4\n', "catalog.absent-state")):
            folder = os.path.join(self.tmp, "blocks")
            with open(os.path.join(folder, "x.toml"), "w") as f:
                f.write('schema = "opendap.block/v1"\nid = "blk.x"\n' + bad)
            self.assertIn(code, codes(catalog.load(folder).findings), bad)

    def test_unknown_record_fields_are_rejected(self):
        with open(os.path.join(self.tmp, "blocks", "core.toml"), "a") as f:
            f.write('colour = "red"\n')
        self.assertIn("catalog.field-unknown", codes(catalog.load(os.path.join(self.tmp, "blocks")).findings))


class Schemas(unittest.TestCase):
    """The JSON Schemas accept the fixtures and reject what the validator rejects without the catalog."""

    def validate(self, schema, path):
        code = ("import json,sys,tomllib,jsonschema;"
                "jsonschema.Draft202012Validator(json.load(open(sys.argv[1]))).validate(tomllib.load(open(sys.argv[2],'rb')))")
        return subprocess.run(["uv", "run", "--quiet", "--no-project", "--python", ">=3.11", "--with",
                               "jsonschema>=4.18", "python", "-c", code, os.path.join(ROOT, "schemas", schema), path],
                              capture_output=True, text=True, env=ENV, timeout=300)

    def test_fixtures_validate(self):
        if not shutil.which("uv"):
            self.skipTest("uv not found")
        for name in ("full", "variant-b"):
            r = self.validate("board-variant.schema.json", os.path.join(VARIANTS, f"{name}.toml"))
            self.assertEqual(r.returncode, 0, r.stderr)
        for f in sorted(os.listdir(os.path.join(BOARD, "blocks"))):
            r = self.validate("block.schema.json", os.path.join(BOARD, "blocks", f))
            self.assertEqual(r.returncode, 0, r.stderr)
        with tempfile.TemporaryDirectory() as tmp:
            bad = os.path.join(tmp, "variant-b.toml")
            with open(bad, "w") as f:
                f.write(read(os.path.join(VARIANTS, "variant-b.toml")).replace('alternate = "mem-16", ', ""))
            self.assertNotEqual(self.validate("board-variant.schema.json", bad).returncode, 0)


class MarkdownCatalog(unittest.TestCase):
    def setUp(self):
        self.cat = catalog.load(os.path.join(FIX, "md", "docs", "feature-blocks.md"))

    def test_blocks_requirements_alternates_and_params(self):
        c = self.cat
        self.assertEqual(sorted(c.active()), ["blk.core", "blk.mem", "blk.mem-supply", "blk.sensor"])
        self.assertEqual(c.blocks["blk.radio"].status, "removed")
        self.assertEqual(c.blocks["blk.core"].must, {"FIX-001", "FIX-004"})
        self.assertEqual(c.blocks["blk.sensor"].requirements, [("FIX-002", "should"), ("FIX-005", None)])
        self.assertEqual(c.blocks["blk.mem-supply"].must, {"FIX-003"})      # "as `blk.mem`"
        self.assertEqual(c.blocks["blk.sensor"].alternates, ["sensor-b"])    # `fit` is a state, not an alternate
        self.assertEqual(c.blocks["blk.mem-supply"].alternates, ["mem-16"])  # one record, two blocks
        self.assertEqual(c.blocks["blk.mem"].params, ["capacity_gb"])
        self.assertEqual(c.blocks["blk.core"].alternates, [])

    def test_absent_state_and_software_rows(self):
        c = self.cat
        self.assertTrue(c.blocks["blk.core"].absent_text.startswith("Not applicable"))
        self.assertIn("SENSOR_EN", c.blocks["blk.sensor"].absent_text)
        self.assertEqual(c.blocks["blk.sensor"].software,
                         {"devicetree": "sensor0", "compatible": ["acme,tiny-sensor"],
                          "provides": ["cc.opendap.Blackbird.Hw.Fixture", "cc.opendap.Blackbird.Hw.Probe"], "description": ["sensors"],
                          "note": c.blocks["blk.sensor"].software["note"]})
        self.assertEqual(c.blocks["blk.mem-supply"].software["devicetree"], "/memory@0")   # one record, two blocks
        self.assertEqual(c.blocks["blk.mem"].software["description"], ["identity", "power"])
        self.assertIsNone(c.blocks["blk.core"].software["devicetree"])

    def test_sub_blocks_row(self):
        c = self.cat
        self.assertEqual(c.blocks["blk.core"].sub_blocks, ["blk.core-power", "blk.core-io"])
        self.assertEqual(c.blocks["blk.sensor"].sub_blocks, [])
        self.assertEqual(c.owner("blk.core-io"), ("blk.core", "sub_block"))
        self.assertEqual(c.blocks["blk.mem-supply"].sub_blocks, ["blk.mem-supply-ldo"])   # one record, two blocks:
        self.assertEqual(c.blocks["blk.mem"].sub_blocks, ["blk.mem-bank"])                # the longest prefix owns it

    def test_summary_table_disagreement_is_a_warning(self):
        v = variantfile.load(os.path.join(FIX, "md", "variants", "prod.toml"))
        found = variantfile.validate(v, self.cat)
        self.assertEqual([(f["level"], f["code"]) for f in found], [("warning", "catalog.table-state")])
        self.assertIn("blk.mem", found[0]["where"])

    def test_prefix_owner(self):
        self.assertEqual(self.cat.owner("blk.mem-supply"), ("blk.mem-supply", "catalog"))
        self.assertEqual(self.cat.owner("blk.core-ldo"), ("blk.core", "prefix"))
        self.assertEqual(self.cat.owner("blk.other"), (None, "unknown"))


if __name__ == "__main__":
    unittest.main()
