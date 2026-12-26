"""Tests for pcb/consumes.py: the libs checkout a component pins (component.toml [consumes], D-LIBS-PIN), found
through odw.workspace, and the ODAP_LIBS_DIR its KiCad projects read.

Run from electronics/: python3 -m unittest tests.test_consumes
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

for _k in [k for k in os.environ if k.startswith("GIT_")]:   # tests never inherit a hook's GIT_* (HL-64)
    del os.environ[_k]

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TOOL = os.path.join(ROOT, "pcb", "consumes.py")
sys.path.insert(0, os.path.join(ROOT, "pcb"))

import consumes  # noqa: E402


def git(cwd, *args):
    """git without the user's configuration (signing, an editor for tags)."""
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_EDITOR": "true"}
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=cwd, check=True,
                   capture_output=True, env=env, stdin=subprocess.DEVNULL, timeout=60)


class Workspace(unittest.TestCase):
    """A workspace with a libs checkout tagged v1 and a component that pins it."""

    def setUp(self):
        self.ws = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.ws)
        self.env = {k: v for k, v in os.environ.items() if k not in ("ODAP_LIBS_DIR", "ODAP_WORKSPACE_DIR")}
        self.libs = os.path.join(self.ws, "public", "libs")
        os.makedirs(self.libs)
        git(self.libs, "init", "-q")
        open(os.path.join(self.libs, "a.txt"), "w").close()
        git(self.libs, "add", "a.txt")
        git(self.libs, "commit", "-q", "-m", "one")
        git(self.libs, "tag", "v1")
        with open(os.path.join(self.ws, "repos.tsv"), "w") as fh:
            fh.write("path\trepository\npublic/libs\topendap-project/libs\n")
        self.comp = os.path.join(self.ws, "public", "t1", "faceplate")
        self.proj = os.path.join(self.comp, "hardware", "flex")
        os.makedirs(self.proj)
        self.pin("v1")
        self.saved = dict(os.environ)
        os.environ.clear()
        os.environ.update(self.env)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(self.saved)))

    def pin(self, tag):
        with open(os.path.join(self.comp, "component.toml"), "w") as fh:
            fh.write('[consumes]\nlibs = "%s"\n' % tag)

    def run_tool(self, *args, env=None):
        return subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True,
                              env={**self.env, **(env or {})})

    def test_pinned_checkout_is_found_from_a_project_file(self):
        pcb = os.path.join(self.proj, "flex.kicad_pcb")
        self.assertEqual(os.path.realpath(consumes.libs_dir(pcb)), os.path.realpath(self.libs))
        r = self.run_tool("libs-dir", pcb)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(os.path.realpath(r.stdout.strip()), os.path.realpath(self.libs))
        self.assertEqual(consumes.kicad_env(pcb, {})["ODAP_LIBS_DIR"], str(consumes.libs_dir(pcb)))

    def test_a_component_without_a_libs_pin(self):
        os.remove(os.path.join(self.comp, "component.toml"))
        self.assertIsNone(consumes.libs_dir(self.proj))
        r = self.run_tool("libs-dir", self.proj)
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertNotIn("ODAP_LIBS_DIR", consumes.kicad_env(self.proj, {}))

    def test_a_checkout_past_the_tag_reads_the_tag_from_a_pinned_worktree(self):
        open(os.path.join(self.libs, "b.txt"), "w").close()
        git(self.libs, "add", "b.txt")
        git(self.libs, "commit", "-q", "-m", "two")
        r = self.run_tool("libs-dir", self.proj)
        self.assertEqual(r.returncode, 0, r.stderr)
        pinned = r.stdout.strip()
        self.assertEqual(os.path.realpath(pinned), os.path.realpath(os.path.join(self.ws, ".state", "pins", "libs@v1")))
        self.assertFalse(os.path.exists(os.path.join(pinned, "b.txt")))
        self.assertTrue(os.path.exists(os.path.join(self.libs, "b.txt")))

    def test_a_named_checkout_off_the_tag_fails_with_the_fix(self):
        open(os.path.join(self.libs, "b.txt"), "w").close()
        git(self.libs, "add", "b.txt")
        git(self.libs, "commit", "-q", "-m", "two")
        r = self.run_tool("libs-dir", self.proj, env={"ODAP_LIBS_DIR": self.libs})
        self.assertEqual(r.returncode, 1)
        self.assertIn("error workspace.pin_mismatch", r.stderr)
        self.assertIn("checkout v1", r.stderr)

    def test_unknown_tag_and_no_checkout(self):
        self.pin("v9")
        r = self.run_tool("libs-dir", self.proj)
        self.assertEqual(r.returncode, 2)
        self.assertIn("workspace.pin_unknown", r.stderr)
        self.pin("v1")
        r = self.run_tool("libs-dir", self.proj, env={"ODAP_LIBS_DIR": os.path.join(self.ws, "nowhere")})
        self.assertEqual(r.returncode, 2)
        self.assertIn("workspace.repo_not_found", r.stderr)

    def test_odap_libs_dir_names_the_checkout(self):
        other = os.path.join(self.ws, "elsewhere")
        git(self.ws, "clone", "-q", self.libs, other)
        r = self.run_tool("libs-dir", self.proj, env={"ODAP_LIBS_DIR": other})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), other)

    def test_expand_resolves_the_pin_and_the_project_folder(self):
        libs = os.path.realpath(str(consumes.libs_dir(self.proj)))
        got = consumes.expand("${M}/a.step", self.proj, {"M": "${ODAP_LIBS_DIR}/kicad/3dmodels"})
        self.assertEqual(os.path.realpath(os.path.dirname(got)), os.path.join(libs, "kicad", "3dmodels"))
        self.assertEqual(consumes.expand("${KIPRJMOD}/../lib/x", self.proj), self.proj + "/../lib/x")
        self.assertEqual(consumes.expand("${OTHER}/x", self.proj), "${OTHER}/x")

    def test_expand_without_a_pin_uses_odap_libs_dir_or_leaves_the_variable(self):
        os.remove(os.path.join(self.comp, "component.toml"))
        self.assertEqual(consumes.expand("${ODAP_LIBS_DIR}/k", self.proj, env={}), "${ODAP_LIBS_DIR}/k")
        self.assertEqual(consumes.expand("${ODAP_LIBS_DIR}/k", self.proj, env={"ODAP_LIBS_DIR": "/l"}), "/l/k")

    def test_expand_reports_a_pin_the_workspace_cannot_serve(self):
        self.pin("v9")
        with self.assertRaises(consumes.clikit.CliError) as e:
            consumes.expand("${ODAP_LIBS_DIR}/k", self.proj)
        self.assertEqual(e.exception.code, "workspace.pin_unknown")
        self.assertEqual(consumes.expand("${KIPRJMOD}/k", self.proj), self.proj + "/k")  # no lookup without the variable

    def test_render_runs_kicad_cli_with_the_pin(self):
        sys.path.insert(0, os.path.join(ROOT, "render"))
        sys.path.insert(0, os.path.join(ROOT, "..", "core", "render"))  # normalize
        import kicad_render
        pcb = os.path.join(self.proj, "flex.kicad_pcb")
        env = kicad_render._env(tempfile.mkdtemp(dir=self.ws), "", pcb)
        self.assertEqual(env["ODAP_LIBS_DIR"], str(consumes.libs_dir(pcb)))
        self.assertFalse([k for k in env if k.startswith("GIT_")])

    def test_importing_consumes_leaves_this_folders_tests_package(self):
        # consumes.py reaches odw in core/ by appending it to sys.path: put first, core/tests would shadow this
        # folder's tests package, and `unittest tests.test_consumes tests.test_cli_contract` would fail
        probe = ("import sys; sys.path.insert(0, 'pcb'); import consumes, tests.test_cli_contract; "
                 "print(tests.test_cli_contract.__file__)")
        r = subprocess.run([sys.executable, "-c", probe], cwd=ROOT, capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(os.path.realpath(r.stdout.strip()), os.path.realpath(os.path.join(ROOT, "tests", "test_cli_contract.py")))

    def test_repo_dir_serves_any_consumed_repository(self):
        tools = os.path.join(self.ws, "public", "tools")
        os.makedirs(tools)
        git(tools, "init", "-q")
        open(os.path.join(tools, "t.txt"), "w").close()
        git(tools, "add", "t.txt")
        git(tools, "commit", "-q", "-m", "one")
        git(tools, "tag", "v2")
        open(os.path.join(tools, "u.txt"), "w").close()
        git(tools, "add", "u.txt")
        git(tools, "commit", "-q", "-m", "two")              # the working copy has moved past the tag
        with open(os.path.join(self.ws, "repos.tsv"), "a") as fh:
            fh.write("public/tools\topendap-project/tools\n")
        with open(os.path.join(self.comp, "component.toml"), "w") as fh:
            fh.write('[consumes]\nlibs = "v1"\ntools = "v2"\n')
        r = self.run_tool("repo-dir", "tools", self.proj)
        self.assertEqual(r.returncode, 0, r.stderr)
        pin = r.stdout.strip()
        self.assertTrue(pin.endswith(os.path.join(".state", "pins", "tools@v2")), pin)
        self.assertTrue(os.path.isfile(os.path.join(pin, "t.txt")))
        self.assertFalse(os.path.exists(os.path.join(pin, "u.txt")))
        r = self.run_tool("repo-dir", "libs", self.proj)
        self.assertEqual(os.path.realpath(r.stdout.strip()), os.path.realpath(self.libs))
        r = self.run_tool("repo-dir", "parts", self.proj)    # not pinned: nothing printed
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        r = self.run_tool("repo-dir", "../x", self.proj)
        self.assertEqual(r.returncode, 2)

    def test_usage(self):
        self.assertEqual(self.run_tool().returncode, 2)
        self.assertEqual(self.run_tool("--help").returncode, 0)


if __name__ == "__main__":
    unittest.main()
