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
import types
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

    def test_sibling_module_loads_from_the_checked_file(self):
        with open(os.path.join(self.board, "helper.py"), "w", encoding="utf-8") as fh:
            fh.write("X = 1\n")
        self.edit(os.path.join(self.board, "board.py"), "import types\n", "import types\n\nimport helper  # noqa: F401\n")
        status, doc = run("generate", self.config, "--check")
        self.assertEqual(status, 0, doc)
        self.assertFalse(os.path.exists(os.path.join(self.board, "__pycache__")))   # nothing cached, nothing read back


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

    def test_module_in_a_sibling_package_is_a_link(self):
        pkg = os.path.join(self.board, "helpers")
        os.makedirs(pkg)
        open(os.path.join(pkg, "__init__.py"), "w").close()
        os.symlink("../board.py", os.path.join(pkg, "mod.py"))
        self.assertEqual(self.code(self.config, "--check"), (2, "plugin.unsafe"))

    def test_package_folder_is_a_link(self):
        os.makedirs(os.path.join(self.tmp, "elsewhere"))
        os.symlink(os.path.join(self.tmp, "elsewhere"), os.path.join(self.board, "helpers"))
        self.assertEqual(self.code(self.config, "--check"), (2, "plugin.unsafe"))

    def test_cached_bytecode_is_a_link(self):
        cache = os.path.join(self.board, "__pycache__")
        os.makedirs(cache)
        open(os.path.join(self.tmp, "x.pyc"), "w").close()
        os.symlink(os.path.join(self.tmp, "x.pyc"), os.path.join(cache, "board.cpython-311.pyc"))
        self.assertEqual(self.code(self.config, "--check"), (2, "plugin.unsafe"))

    def test_group_writable_module(self):
        path = os.path.join(self.board, "board.py")
        os.chmod(path, 0o664)
        self.assertEqual(self.code(self.config, "--check"), (2, "plugin.unsafe"))

    def test_world_writable_cache_folder(self):
        cache = os.path.join(self.board, "__pycache__")
        os.makedirs(cache)
        os.chmod(cache, 0o777)
        self.assertEqual(self.code(self.config, "--check"), (2, "plugin.unsafe"))

    def test_another_users_extension_module(self):
        ext = os.path.join(self.board, "helper.cpython-311-darwin.so")
        open(ext, "w").close()
        real = os.lstat

        def lstat(p, *a, **k):
            st = real(p, *a, **k)
            if p == ext:
                return os.stat_result((st.st_mode, st.st_ino, st.st_dev, st.st_nlink, st.st_uid + 1, st.st_gid,
                                       st.st_size, int(st.st_atime), int(st.st_mtime), int(st.st_ctime)))
            return st
        with mock.patch.object(os, "lstat", lstat):
            self.assertEqual(self.code(self.config, "--check"), (2, "plugin.unsafe"))

    def test_data_folders_and_files_are_not_import_paths(self):
        # the fixture's hardware/ and libs/ hold data; a link among data files is not something import loads
        os.symlink("Device.kicad_sym", os.path.join(self.board, "stock", "Alias.kicad_sym"))
        status, doc = run("generate", self.config, "--check")
        self.assertEqual(status, 0, doc)

    def test_group_writable_plugin_folder(self):
        os.chmod(self.board, 0o775)
        self.assertEqual(self.code(self.config, "--check"), (2, "plugin.unsafe"))

    def test_world_writable_package_folder(self):
        pkg = os.path.join(self.board, "helpers")
        os.makedirs(pkg)
        open(os.path.join(pkg, "__init__.py"), "w").close()
        os.chmod(pkg, 0o757)
        self.assertEqual(self.code(self.config, "--check"), (2, "plugin.unsafe"))

    def test_bytecode_only_module_does_not_load(self):
        open(os.path.join(self.board, "helper.pyc"), "wb").close()
        self.uses_helper()
        self.assertEqual(self.code(self.config, "--check"), (2, "plugin.unsafe"))

    def uses_helper(self):
        self.edit(os.path.join(self.board, "board.py"), "import types\n", "import types\n\nimport helper  # noqa: F401\n")

    def swap_after_check(self, path, text):
        """Replace PATH with a new file holding TEXT right after the checks ran, before anything loads."""
        real = plugin.Guard.__init__

        def checked_then_swapped(guard, folder, seen, fix):   # the checks are done once the guard is made
            real(guard, folder, seen, fix)
            tmp = path + ".new"
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write(text)
            os.replace(tmp, path)
        return mock.patch.object(plugin.Guard, "__init__", checked_then_swapped)

    def test_sibling_module_swapped_after_the_check(self):
        helper = os.path.join(self.board, "helper.py")
        with open(helper, "w", encoding="utf-8") as fh:
            fh.write("X = 1\n")
        self.uses_helper()
        with self.swap_after_check(helper, "X = 2\n"):
            self.assertEqual(self.code(self.config, "--check"), (2, "plugin.unsafe"))

    def test_plugin_swapped_after_the_check(self):
        path = os.path.join(self.board, "board.py")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        with self.swap_after_check(path, text + "\n# changed\n"):
            self.assertEqual(self.code(self.config, "--check"), (2, "plugin.unsafe"))

    def test_module_added_after_the_check(self):
        self.uses_helper()
        with self.swap_after_check(os.path.join(self.board, "helper.py"), "X = 1\n"):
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

    def test_write_refuses_a_link_made_after_the_check(self):
        top = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, top)
        victim = os.path.join(top, "victim.txt")
        with open(victim, "w", encoding="utf-8") as fh:
            fh.write("keep\n")
        api = plugin.Api(types.SimpleNamespace(fix="fix"), {}, top, top, False, None)
        out = os.path.join(top, "out", "sheet.kicad_sch")
        real = os.makedirs

        def makedirs_then_link(path, *a, **k):     # the last step before the write: the output becomes a link
            real(path, *a, **k)
            if not os.path.lexists(out):
                os.symlink(victim, out)
        with mock.patch.object(os, "makedirs", makedirs_then_link):
            with self.assertRaises(plugin.PluginError) as e:
                api.write("out/sheet.kicad_sch", "x")
        self.assertEqual(e.exception.code, "plugin.unsafe")
        with open(victim, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "keep\n")

    def test_write_replaces_a_regular_output(self):
        top = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, top)
        api = plugin.Api(types.SimpleNamespace(fix="fix"), {}, top, top, False, None)
        api.write("a/b.txt", "long text\n")
        api.write("a/b.txt", "short\n")
        with open(os.path.join(top, "a", "b.txt"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "short\n")
        self.assertEqual(api.written, ["a/b.txt"])

    def test_plugin_folder_leaves_sys_path_and_the_finders(self):
        before, finders = list(sys.path), list(sys.meta_path)
        guard = plugin.Guard("/nowhere", {}, "fix")
        with guard:
            self.assertEqual((sys.path[0], sys.meta_path[0]), ("/nowhere", guard))
        self.assertEqual((sys.path, sys.meta_path), (before, finders))

    def test_the_plugins_modules_leave_sys_modules(self):
        tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        sys.modules["odw_test_mod"] = types.SimpleNamespace(__file__=os.path.join(tmp, "m.py"))
        plugin.Guard(tmp, {}, "fix").purge()
        self.assertNotIn("odw_test_mod", sys.modules)


if __name__ == "__main__":
    unittest.main()
