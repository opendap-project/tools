"""The part record (opendap.part/v1, libs parts/manifest.toml): its ids and its check, offline.

Run from parts/: python3 -m unittest discover -s record/tests
"""
import os
import pathlib
import sys
import tempfile
import tomllib
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
sys.path.append(os.path.join(HERE, "..", "..", "..", "core"))

from record import manifest  # noqa: E402

LEGACY = """# Header comment kept.

[[file]]
mpn = "MAX98357AETE+T"
manufacturer = "Analog Devices"
kind = "datasheet"
url = "https://example.com/a.pdf"
revision = "Rev 1"
sha256 = "0000000000000000000000000000000000000000000000000000000000000000"
redistributable = false

[[file]]
mpn = "MAX98357AETE+T"
manufacturer = "Analog Devices"
kind = "datasheet"
url = ""
# a comment inside an entry stays
redistributable = false

[[file]]
mpn = "DF40C-30DS/DP-0.4V"
manufacturer = "Würth Elektronik eiSos"
kind = "other"
url = "https://example.com/b.pdf"
redistributable = false
"""


class Keys(unittest.TestCase):
    def test_manufacturer_key_is_lower_kebab_ascii(self):
        self.assertEqual(manifest.manufacturer_key("Würth Elektronik eiSos"), "wurth-elektronik-eisos")
        self.assertEqual(manifest.manufacturer_key("C&K"), "c-k")

    def test_mpn_key_follows_the_file_name_rule(self):
        self.assertEqual(manifest.mpn_key("MAX98357AETE+T"), "MAX98357AETE-T")
        self.assertEqual(manifest.mpn_key("DF40C-30DS/DP-0.4V"), "DF40C-30DS-DP-0.4V")
        self.assertEqual(manifest.mpn_key("Pentaconn 4.4 mm jack"), "Pentaconn-4.4-mm-jack")


class Ids(unittest.TestCase):
    def test_assigns_ids_in_order_with_a_counter_for_repeats(self):
        doc = tomllib.loads(manifest.assign_ids(LEGACY))
        self.assertEqual(doc["schema"], "opendap.part/v1")
        self.assertEqual([f["id"] for f in doc["file"]], [
            "analog-devices/MAX98357AETE-T/datasheet",
            "analog-devices/MAX98357AETE-T/datasheet-2",
            "wurth-elektronik-eisos/DF40C-30DS-DP-0.4V/other"])

    def test_changes_nothing_else(self):
        before = tomllib.loads(LEGACY)["file"]
        after = tomllib.loads(manifest.assign_ids(LEGACY))["file"]
        self.assertEqual([{k: v for k, v in f.items() if k != "id"} for f in after], before)
        out = manifest.assign_ids(LEGACY)
        self.assertIn("# Header comment kept.", out)
        self.assertIn("# a comment inside an entry stays", out)

    def test_is_idempotent_and_never_renames(self):
        once = manifest.assign_ids(LEGACY)
        self.assertEqual(manifest.assign_ids(once), once)
        renamed = once.replace('"analog-devices/MAX98357AETE-T/datasheet"', '"analog-devices/MAX98357AETE-T/datasheet-9"')
        doc = tomllib.loads(manifest.assign_ids(renamed + LEGACY.split("\n\n", 1)[1]))
        ids = [f["id"] for f in doc["file"]]
        self.assertEqual(ids[0], "analog-devices/MAX98357AETE-T/datasheet-9")  # kept as written
        self.assertEqual(len(ids), len(set(ids)))  # new entries skip every id in use
        self.assertIn("analog-devices/MAX98357AETE-T/datasheet", ids[3:])

    def test_the_result_passes_the_check(self):
        self.assertEqual(manifest.errors(tomllib.loads(manifest.assign_ids(LEGACY))), [])


class Check(unittest.TestCase):
    def setUp(self):
        self.doc = tomllib.loads(manifest.assign_ids(LEGACY))

    def test_legacy_manifest_fails(self):  # negative control: no schema key, no ids
        errs = manifest.errors(tomllib.loads(LEGACY))
        self.assertTrue(any("schema" in e for e in errs), errs)
        self.assertTrue(any("'id' is a required property" in e for e in errs), errs)

    def test_duplicate_id_fails(self):  # negative control: the schema alone cannot see it
        self.doc["file"][1]["id"] = self.doc["file"][0]["id"]
        self.assertEqual(manifest.errors(self.doc),
                         ["file/1/id: 'analog-devices/MAX98357AETE-T/datasheet' is also file/0's id"])

    def test_id_of_another_kind_fails(self):  # negative control: the id ends with its own kind
        self.doc["file"][2]["id"] = "wurth-elektronik-eisos/DF40C-30DS-DP-0.4V/datasheet"
        errs = manifest.errors(self.doc)
        self.assertTrue(errs and all(e.startswith("file/2/id") for e in errs), errs)

    def test_unknown_field_fails(self):  # negative control: schema errors come through
        self.doc["file"][0]["colour"] = "blue"
        self.assertTrue(manifest.errors(self.doc))


def libs_tree(tmp):
    """A libs checkout's key data: ECS under 'ecs' with its display name, C&K as a land folder 'ck' only."""
    root = pathlib.Path(tmp)
    (root / "kicad" / "generator" / "parts" / "ecs").mkdir(parents=True)
    (root / "kicad" / "generator" / "parts" / "ecs" / "X1.toml").write_text('[part]\nmanufacturer = "ECS Inc."\n')
    (root / "kicad" / "generator" / "lands" / "ck").mkdir(parents=True)
    (root / "kicad" / "footprints" / "ck.pretty").mkdir(parents=True)
    return root


ECS = """[[file]]
mpn = "ECS-2016MV-120-BN-TR"
manufacturer = "ECS Inc."
kind = "datasheet"
url = ""
redistributable = false

[[file]]
mpn = "PTS815"
manufacturer = "C&K"
kind = "datasheet"
url = ""
redistributable = false

[[file]]
mpn = "N1"
manufacturer = "New Maker Ltd."
kind = "datasheet"
url = ""
redistributable = false
"""


class LibraryKeys(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.keys = manifest.Keys.load(libs_tree(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_keys_come_from_the_library_then_the_name(self):
        ids = [f["id"] for f in tomllib.loads(manifest.assign_ids(ECS, self.keys))["file"]]
        self.assertEqual(ids, ["ecs/ECS-2016MV-120-BN-TR/datasheet", "ck/PTS815/datasheet",
                               "new-maker-ltd/N1/datasheet"])

    def test_derived_key_of_ecs_fails_the_check(self):  # negative control: ecs-inc is not the library key
        doc = tomllib.loads(manifest.assign_ids(ECS))
        self.assertEqual(doc["file"][0]["id"], "ecs-inc/ECS-2016MV-120-BN-TR/datasheet")
        errs = manifest.errors(doc, self.keys)
        self.assertEqual(len(errs), 2, errs)  # ECS and C&K (c-k), not the maker without a library
        self.assertIn("the library key of 'ECS Inc.' is 'ecs'", errs[0])
        self.assertIn("'c-k'", errs[1])

    def test_without_libs_no_key_rule(self):
        self.assertEqual(manifest.errors(tomllib.loads(manifest.assign_ids(ECS)), None), [])

    def test_no_library_tree_gives_no_keys(self):
        self.assertIsNone(manifest.Keys.load(self.tmp.name + "/nowhere"))

    def test_one_maker_under_two_keys_is_refused(self):
        root = pathlib.Path(self.tmp.name)
        (root / "kicad" / "generator" / "bga" / "ecs-inc").mkdir(parents=True)
        (root / "kicad" / "generator" / "bga" / "ecs-inc" / "Y.toml").write_text('manufacturer = "ECS Inc."\n')
        with self.assertRaises(ValueError):
            manifest.Keys.load(root)


if __name__ == "__main__":
    unittest.main()
