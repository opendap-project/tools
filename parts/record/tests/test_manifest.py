"""The part record (opendap.part/v1, libs parts/manifest.toml): its ids and its check, offline.

Run from parts/: python3 -m unittest discover -s record/tests
"""
import os
import pathlib
import subprocess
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
mpn = "EXA98357AETE+T"
manufacturer = "Analog Devices"
kind = "datasheet"
url = "https://example.com/a.pdf"
revision = "Rev 1"
sha256 = "0000000000000000000000000000000000000000000000000000000000000000"
redistributable = false

[[file]]
mpn = "EXA98357AETE+T"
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

    def test_mpn_key_is_lower_kebab_ascii(self):
        self.assertEqual(manifest.mpn_key("EXA98357AETE+T"), "exa98357aete-t")
        self.assertEqual(manifest.mpn_key("DF40C-30DS/DP-0.4V"), "df40c-30ds-dp-0-4v")
        self.assertEqual(manifest.mpn_key("S2B-PH-SM4-TB(LF)(SN)"), "s2b-ph-sm4-tb-lf-sn")
        self.assertEqual(manifest.mpn_key("Pentaconn 4.4 mm jack"), "pentaconn-4-4-mm-jack")

    def test_mpn_without_letters_or_digits_is_refused(self):  # negative control
        with self.assertRaises(ValueError):
            manifest.mpn_key("+/")


class Ids(unittest.TestCase):
    def test_assigns_ids_in_order_with_a_counter_for_repeats(self):
        doc = tomllib.loads(manifest.assign_ids(LEGACY))
        self.assertEqual(doc["schema"], "opendap.part/v1")
        self.assertEqual([f["id"] for f in doc["file"]], [
            "analog-devices/exa98357aete-t/datasheet",
            "analog-devices/exa98357aete-t/datasheet-2",
            "wurth-elektronik-eisos/df40c-30ds-dp-0-4v/other"])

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
        renamed = once.replace('"analog-devices/exa98357aete-t/datasheet"', '"analog-devices/exa98357aete-t/datasheet-9"')
        doc = tomllib.loads(manifest.assign_ids(renamed + LEGACY.split("\n\n", 1)[1]))
        ids = [f["id"] for f in doc["file"]]
        self.assertEqual(ids[0], "analog-devices/exa98357aete-t/datasheet-9")  # kept as written
        self.assertEqual(len(ids), len(set(ids)))  # new entries skip every id in use
        self.assertIn("analog-devices/exa98357aete-t/datasheet", ids[3:])

    def test_the_result_passes_the_check(self):
        self.assertEqual(manifest.errors(tomllib.loads(manifest.assign_ids(LEGACY))), [])

    def test_mpns_that_fold_to_one_key_take_a_counter(self):  # the exact MPN stays in mpn
        text = LEGACY.replace('mpn = "EXA98357AETE+T"\nmanufacturer = "Analog Devices"\nkind = "datasheet"\nurl = ""',
                              'mpn = "EXA98357AETE/T"\nmanufacturer = "Analog Devices"\nkind = "datasheet"\nurl = ""')
        doc = tomllib.loads(manifest.assign_ids(text))
        self.assertEqual([(f["mpn"], f["id"]) for f in doc["file"][:2]], [
            ("EXA98357AETE+T", "analog-devices/exa98357aete-t/datasheet"),
            ("EXA98357AETE/T", "analog-devices/exa98357aete-t/datasheet-2")])
        self.assertEqual(manifest.errors(doc), [])


class Rekey(unittest.TestCase):
    def old(self):
        """A manifest with the earlier ids (MPN case and dots kept), as libs held them before the rekey."""
        n = iter(["analog-devices/EXA98357AETE-T/datasheet", "analog-devices/EXA98357AETE-T/datasheet-2",
                  "wurth-elektronik-eisos/DF40C-30DS-DP-0.4V/other"])
        return 'schema = "opendap.part/v1"\n\n' + "".join(
            part if i == 0 else f'[[file]]\nid = "{next(n)}"\n' + part
            for i, part in enumerate(LEGACY.split("[[file]]\n")))

    def test_recomputes_every_id_and_changes_nothing_else(self):
        text = self.old()
        new, moved = manifest.rekey(text)
        self.assertEqual(moved, [
            ("analog-devices/EXA98357AETE-T/datasheet", "analog-devices/exa98357aete-t/datasheet"),
            ("analog-devices/EXA98357AETE-T/datasheet-2", "analog-devices/exa98357aete-t/datasheet-2"),
            ("wurth-elektronik-eisos/DF40C-30DS-DP-0.4V/other", "wurth-elektronik-eisos/df40c-30ds-dp-0-4v/other")])
        strip = lambda t: [{k: v for k, v in f.items() if k != "id"} for f in tomllib.loads(t)["file"]]  # noqa: E731
        self.assertEqual(strip(new), strip(text))
        self.assertEqual([a for a, b in zip(text.splitlines(), new.splitlines()) if a != b],
                         [ln for ln in text.splitlines() if ln.startswith("id = ")])
        self.assertEqual(manifest.errors(tomllib.loads(new)), [])
        self.assertEqual(manifest.rekey(new), (new, []))  # once rekeyed, nothing moves

    def test_old_ids_fail_the_check(self):  # negative control: the earlier format is no longer valid
        errs = manifest.errors(tomllib.loads(self.old()))
        self.assertTrue(errs and all(e.startswith("file/") and "/id" in e for e in errs), errs)

    def test_citations_are_found_in_tracked_files_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
            git = lambda *a: subprocess.run(["git", "-C", tmp, *a], check=True, env=env,  # noqa: E731
                                            capture_output=True)
            git("init", "-q")
            pathlib.Path(tmp, "bom.toml").write_text('id = "analog-devices/EXA98357AETE-T/datasheet-2"\n')
            pathlib.Path(tmp, "loose.md").write_text("analog-devices/EXA98357AETE-T/datasheet\n")  # untracked
            git("add", "bom.toml")
            ids = ["analog-devices/EXA98357AETE-T/datasheet", "analog-devices/EXA98357AETE-T/datasheet-2"]
            self.assertEqual(manifest.citations(ids, [tmp]),
                             [(os.path.join(tmp, "bom.toml"), "analog-devices/EXA98357AETE-T/datasheet-2")])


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
                         ["file/1/id: 'analog-devices/exa98357aete-t/datasheet' is also file/0's id"])

    def test_id_of_another_kind_fails(self):  # negative control: the id ends with its own kind
        self.doc["file"][2]["id"] = "wurth-elektronik-eisos/df40c-30ds-dp-0-4v/datasheet"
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
        self.assertEqual(ids, ["ecs/ecs-2016mv-120-bn-tr/datasheet", "ck/pts815/datasheet",
                               "new-maker-ltd/n1/datasheet"])

    def test_check_never_recomputes_a_key(self):  # a maker renamed later moves nothing and fails nothing
        doc = tomllib.loads(manifest.assign_ids(ECS))
        self.assertEqual(doc["file"][0]["id"], "ecs-inc/ecs-2016mv-120-bn-tr/datasheet")
        self.assertEqual(manifest.errors(doc), [])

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
