"""The part record (opendap.part/v1, libs parts/manifest.toml): its ids and its check, offline.

Run from parts/: python3 -m unittest discover -s record/tests
"""
import os
import sys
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


if __name__ == "__main__":
    unittest.main()
