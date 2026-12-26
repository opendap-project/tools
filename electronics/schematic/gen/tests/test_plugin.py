"""odw sch generate's plugin rules and its check, on copies of the fixture board in scratch git repositories:
a plugin or CONFIG that is a link, a plugin outside the repository, CONFIG outside any repository, another
user's file, a wrong API version, a plugin that never configures, a failing plugin; and --check reporting an
output that differs, one that is missing and one that should be gone. Each refusal is status 2 with its code."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
GEN = os.path.dirname(HERE)
sys.path.insert(0, os.path.dirname(GEN))
sys.path.insert(0, GEN)
for _k in [k for k in os.environ if k.startswith("GIT_")]:   # tests never inherit a hook's GIT_* (HL-64)
    del os.environ[_k]

import generate  # noqa: E402
from gen import plugin  # noqa: E402

BOARD = os.path.join(HERE, "fixtures", "board")


def run(*args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        status = generate.main(list(args) + ["--json"])
    text = out.getvalue()
    return status, (json.loads(text) if text.strip() else {})


class Repo(unittest.TestCase):
    """A scratch git repository holding a copy of the fixture board at board/."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        subprocess.run(["git", "init", "-q", self.tmp], check=True, env=env)
        self.board = os.path.join(self.tmp, "board")
        shutil.copytree(BOARD, self.board, ignore=shutil.ignore_patterns("__pycache__"))
        self.config = os.path.join(self.board, "hardware", "fixture-board", "schematic.toml")

    def edit(self, path, old, new):
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn(old, text)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text.replace(old, new))

    def code(self, *args):
        status, doc = run("generate", *args)
        return status, doc.get("error", {}).get("code")


class Accepted(Repo):
    def test_copy_is_current(self):
        status, doc = run("generate", self.config, "--check")
        self.assertEqual(status, 0, doc)


class Refused(Repo):
    def test_plugin_is_a_link(self):
        os.rename(os.path.join(self.board, "board.py"), os.path.join(self.board, "real.py"))
        os.symlink("real.py", os.path.join(self.board, "board.py"))
        self.assertEqual(self.code(self.config, "--check"), (2, "plugin.unsafe"))

    def test_sibling_module_is_a_link(self):
        os.symlink("board.py", os.path.join(self.board, "helper.py"))
        self.assertEqual(self.code(self.config, "--check"), (2, "plugin.unsafe"))

    def test_config_is_a_link(self):
        link = os.path.join(self.board, "hardware", "fixture-board", "link.toml")
        os.symlink("schematic.toml", link)
        self.assertEqual(self.code(link, "--check"), (2, "plugin.unsafe"))

    def test_plugin_outside_the_repository(self):
        outside = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, outside)
        shutil.copy(os.path.join(self.board, "board.py"), outside)
        rel = os.path.relpath(os.path.join(os.path.realpath(outside), "board.py"), os.path.dirname(self.config))
        self.edit(self.config, 'plugin = "../../board.py"', f'plugin = "{rel}"')
        self.assertEqual(self.code(self.config, "--check"), (2, "plugin.unsafe"))

    def test_absolute_plugin_path(self):
        self.edit(self.config, 'plugin = "../../board.py"', f'plugin = "{os.path.join(self.board, "board.py")}"')
        self.assertEqual(self.code(self.config, "--check"), (2, "input.invalid"))

    def test_folder_reached_through_a_link(self):
        os.symlink(self.board, os.path.join(self.tmp, "alias"))
        self.edit(self.config, 'plugin = "../../board.py"', 'plugin = "../../../alias/board.py"')
        self.assertEqual(self.code(self.config, "--check"), (2, "plugin.unsafe"))

    def test_config_outside_any_repository(self):
        shutil.rmtree(os.path.join(self.tmp, ".git"))
        self.assertEqual(self.code(self.config, "--check"), (2, "input.invalid"))

    def test_another_users_module(self):
        with mock.patch.object(os, "getuid", return_value=os.getuid() + 1):
            self.assertEqual(self.code(self.config, "--check"), (2, "plugin.unsafe"))

    def test_wrong_api_version(self):
        self.edit(os.path.join(self.board, "board.py"), "API = 1", "API = 2")
        status, doc = run("generate", self.config, "--check")
        self.assertEqual((status, doc["error"]["code"]), (2, "plugin.api"))
        self.assertIn("API = 1", doc["error"]["fix"][0]["command"])

    def test_plugin_that_never_configures(self):
        self.edit(os.path.join(self.board, "board.py"), "    setup(api)\n", "    return\n")
        self.assertEqual(self.code(self.config, "--check"), (2, "plugin.failed"))

    def test_failing_plugin(self):
        self.edit(os.path.join(self.board, "board.py"), "    setup(api)\n", "    setup(api)\n    1 / 0\n")
        self.assertEqual(self.code(self.config, "--check"), (2, "plugin.failed"))

    def test_output_outside_the_repository(self):
        self.edit(os.path.join(self.board, "board.py"), 'api.remove("stale.kicad_sch")',
                  'api.write("../../../../escape.txt", "x")')
        self.assertEqual(self.code(self.config, "--check"), (2, "plugin.unsafe"))

    def test_wrong_schema(self):
        self.edit(self.config, 'schema = "opendap.schematic/v1"', 'schema = "opendap.schematic/v0"')
        self.assertEqual(self.code(self.config, "--check"), (2, "input.invalid"))

    def test_usage(self):
        self.assertEqual(generate.main([]), 2)
        self.assertEqual(generate.main(["make", self.config]), 2)


class Check(Repo):
    def outputs(self):
        return os.path.join(self.board, "hardware", "fixture-board")

    def test_differs(self):
        self.edit(os.path.join(self.outputs(), "power.kicad_sch"), "Regulator", "Regulater")
        status, doc = run("generate", self.config, "--check")
        self.assertEqual(status, 1)
        self.assertEqual(doc["differs"], [{"file": "power.kicad_sch", "why": "differs"}])

    def test_missing(self):
        os.remove(os.path.join(self.outputs(), "sym-lib-table"))
        status, doc = run("generate", self.config, "--check")
        self.assertEqual((status, doc["differs"]), (1, [{"file": "sym-lib-table", "why": "missing"}]))

    def test_stale(self):
        with open(os.path.join(self.outputs(), "stale.kicad_sch"), "w") as fh:
            fh.write("old")
        status, doc = run("generate", self.config, "--check")
        self.assertEqual((status, doc["differs"]), (1, [{"file": "stale.kicad_sch", "why": "stale"}]))
        self.assertEqual(run("generate", self.config)[0], 0)           # a run removes it
        self.assertFalse(os.path.exists(os.path.join(self.outputs(), "stale.kicad_sch")))

    def test_check_writes_nothing(self):
        os.remove(os.path.join(self.outputs(), "fp-lib-table"))
        run("generate", self.config, "--check")
        self.assertFalse(os.path.exists(os.path.join(self.outputs(), "fp-lib-table")))


class Unit(unittest.TestCase):
    def test_owned_reports_why(self):
        self.assertEqual(plugin.owned(os.path.join(HERE, "nope"), "file"), "does not exist")
        self.assertEqual(plugin.owned(HERE, "file"), "is not a regular file")
        self.assertIsNone(plugin.owned(HERE, "dir"))

    def test_plugin_folder_leaves_sys_path(self):
        before = list(sys.path)
        with plugin.on_path("/nowhere"):
            self.assertEqual(sys.path[0], "/nowhere")
        self.assertEqual(sys.path, before)


if __name__ == "__main__":
    unittest.main()
