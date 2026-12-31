"""Tests for hooks/kicad-check.py (the kicad-erc and kicad-drc hooks' engine) with a stand-in kicad-cli, and for
hooks/kicad-check.sh, the former entry point, which runs it. The hook definitions are tested at the root
(workspace/tests/test_hook_manifest.py).

Run from electronics/: python3 -m unittest tests.test_kicad_check
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TOOL = os.path.join(ROOT, "hooks", "kicad-check.py")
SHELL = os.path.join(ROOT, "hooks", "kicad-check.sh")
# Under a pre-commit hook git exports GIT_DIR and others; the tests must never act on the repository being committed.
for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]

# A stand-in kicad-cli: writes a report to -o, as text or JSON (--format json), and exits 5 when the input's
# name contains "bad" and --exit-code-violations is given, as kicad-cli does on violations. It logs its argv.
FAKE = r'''#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(json.dumps(a) + "\n")
if os.environ.get("FAKE_ENV_LOG"):
    with open(os.environ["FAKE_ENV_LOG"], "a") as f:
        f.write(os.environ.get("ODAP_LIBS_DIR", "-") + "\n")
if a == ["version"]:
    print("10.0.7"); sys.exit(0)
out, src = a[a.index("-o") + 1], a[-1]
bad = "bad" in os.path.basename(src)
if "--format" in a and a[a.index("--format") + 1] == "json":
    v = [{"type": "pin_not_connected", "severity": "error", "description": "Pin not connected",
          "items": [{"description": "Pin 1 of U1", "pos": {"x": 1.0, "y": 2.0}}]}] if bad else []
    doc = {"sheets": [{"path": "/", "violations": v}]} if a[0] == "sch" else \
          {"violations": v, "unconnected_items": [], "schematic_parity": []}
    open(out, "w").write(json.dumps(doc))
else:
    lines = ["** Report **"] + [f"line {i}" for i in range(1, 80 if bad else 3)]
    open(out, "w").write("\n".join(lines) + "\n")
sys.exit(5 if bad and "--exit-code-violations" in a else 0)
'''


sys.path.insert(0, os.path.join(ROOT, "schematic"))
sys.path.insert(0, os.path.join(ROOT, "pcb"))


class Engines(unittest.TestCase):
    """The two engines the hook runs (HL-120): schematic/erc.py and pcb/drc.py, each its kicad-cli arguments and the
    violations of its JSON report as (where, violation)."""

    def test_erc_command_and_report(self):
        import erc
        self.assertEqual(erc.COMMAND, ["sch", "erc", "--severity-error", "--exit-code-violations"])
        a, b = {"type": "pin_not_connected"}, {"type": "label_dangling"}
        report = {"sheets": [{"path": "/", "violations": [a]}, {"path": "/power/", "violations": [b]}, {}]}
        self.assertEqual(erc.found(report), [("/", a), ("/power/", b)])
        self.assertEqual(erc.found({}), [])

    def test_drc_command_and_report(self):
        import drc
        self.assertEqual(drc.COMMAND, ["pcb", "drc", "--schematic-parity", "--severity-error",
                                       "--exit-code-violations"])
        a, b, c = {"type": "clearance"}, {"type": "unconnected_items"}, {"type": "missing_footprint"}
        report = {"violations": [a], "unconnected_items": [b], "schematic_parity": [c]}
        self.assertEqual(drc.found(report), [("", a), ("", b), ("", c)])
        self.assertEqual(drc.found({}), [])

    def test_the_hook_engine_keeps_no_mode_of_its_own(self):
        with open(TOOL, encoding="utf-8") as f:
            src = f.read()
        self.assertNotIn('"--schematic-parity"', src)
        self.assertNotIn('"sheets"', src)


class KicadCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cli = os.path.join(self.tmp, "kicad-cli")
        with open(self.cli, "w") as f:
            f.write(FAKE)
        os.chmod(self.cli, 0o755)
        self.log = os.path.join(self.tmp, "log")
        self.proj = os.path.join(self.tmp, "proj")
        os.makedirs(self.proj)
        for name in ("good", "bad"):
            for ext in (".kicad_pro", ".kicad_sch", ".kicad_pcb"):
                open(os.path.join(self.proj, name + ext), "w").close()
        # A sheet of a project (no same-named .kicad_pro next to it): not checked on its own.
        open(os.path.join(self.proj, "sub.kicad_sch"), "w").close()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_tool(self, *args, cli=True, entry=None):
        env = {**os.environ, "FAKE_LOG": self.log}
        if cli:
            env["KICAD_CLI"] = self.cli
        cmd = [entry] if entry else [sys.executable, TOOL]
        return subprocess.run([*cmd, *args], cwd=self.proj, capture_output=True, text=True, env=env)

    def calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [json.loads(line) for line in f]

    def test_erc_pass_runs_the_same_command(self):
        r = self.run_tool("erc", "good.kicad_sch")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        (call,) = self.calls()
        self.assertEqual(call[:2] + call[2:5], ["sch", "erc", "--severity-error", "--exit-code-violations", "-o"])
        self.assertEqual(call[-1], "good.kicad_sch")

    def test_drc_runs_with_schematic_parity(self):
        self.run_tool("drc", "good.kicad_pcb")
        (call,) = self.calls()
        self.assertEqual(call[:5], ["pcb", "drc", "--schematic-parity", "--severity-error", "--exit-code-violations"])

    def test_failure_prints_the_header_and_60_report_lines(self):
        r = self.run_tool("erc", "good.kicad_sch", "bad.kicad_sch")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout, "")
        lines = r.stderr.splitlines()
        self.assertEqual(lines[0], "KiCad ERC failed: bad.kicad_sch")
        self.assertEqual(lines[1:], ["** Report **"] + [f"line {i}" for i in range(1, 60)])

    def test_files_outside_a_project_are_skipped(self):
        r = self.run_tool("erc", "sub.kicad_sch")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(self.calls(), [])

    def test_no_kicad_cli(self):
        r = subprocess.run([sys.executable, TOOL, "erc", "good.kicad_sch"], cwd=self.proj, capture_output=True,
                           text=True, env={**os.environ, "KICAD_CLI": "", "KICAD_APP": "/nonexistent",
                                           "PATH": os.path.dirname(sys.executable)})
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stderr, "kicad-cli not found. Install KiCad 10 or set KICAD_CLI.\n")

    def test_shell_entry_point_runs_the_engine(self):
        r = self.run_tool("erc", "bad.kicad_sch", entry=SHELL)
        self.assertEqual(r.returncode, 1)
        self.assertTrue(r.stderr.startswith("KiCad ERC failed: bad.kicad_sch\n** Report **\n"))

    def test_json_is_a_check_result(self):
        r = self.run_tool("drc", "--json", "good.kicad_pcb", "bad.kicad_pcb", "sub.kicad_pcb")
        self.assertEqual(r.returncode, 1)
        doc = json.loads(r.stdout)
        self.assertEqual(doc["schema"], "opendap.check-result/v1")
        self.assertEqual(doc["tool"]["name"], "kicad-drc")
        self.assertRegex(doc["generated"], r"^\d{4}-\d\d-\d\dT")
        self.assertIn("repo", doc["subject"])
        by_id = {x["id"]: x for x in doc["results"]}
        self.assertEqual(by_id["kicad-drc:good.kicad_pcb"]["verdict"], "pass")
        self.assertEqual(by_id["kicad-drc:bad.kicad_pcb"]["verdict"], "fail")
        self.assertEqual(by_id["kicad-drc:sub.kicad_pcb"]["verdict"], "skip")
        v = [x for x in doc["results"] if x.get("rule") == "pin_not_connected"]
        self.assertEqual(len(v), 1)
        self.assertEqual(v[0]["verdict"], "fail")
        self.assertEqual(v[0]["location"], {"path": "bad.kicad_pcb"})
        self.assertIn("Pin 1 of U1", v[0]["message"])
        for x in doc["results"]:
            self.assertEqual(set(x) - {"id", "rule", "verdict", "message", "location"}, set())
            self.assertTrue(x["message"])
        self.assertIn("--format", self.calls()[0])
        self.assertTrue(r.stderr.startswith("KiCad DRC failed: bad.kicad_pcb\n"))

    def test_json_validates_against_the_schema_when_available(self):
        try:
            import jsonschema
        except ImportError:
            self.skipTest("jsonschema not installed")
        schema = os.path.join(ROOT, "..", "schemas", "check-result.schema.json")
        if not os.path.isfile(schema):
            self.skipTest("no schemas/ in this tools checkout")
        with open(schema) as f:
            s = json.load(f)
        doc = json.loads(self.run_tool("erc", "--json", "good.kicad_sch", "bad.kicad_sch").stdout)
        jsonschema.validate(doc, s)

    def test_usage(self):
        r = self.run_tool("--help")
        self.assertEqual(r.returncode, 0)
        self.assertTrue(r.stdout.startswith("kicad-check: "))
        for args in ((), ("lint", "x.kicad_sch"), ("erc", "--no-such-flag")):
            r = self.run_tool(*args)
            self.assertEqual(r.returncode, 2, args)
            self.assertRegex(r.stderr, r"error input\.invalid: .*\n  hint: .*\n  fix: ")


class LibsPin(KicadCheck):
    """A project in a component that pins libs runs kicad-cli with ODAP_LIBS_DIR at the pinned checkout."""

    def libs(self, tag):
        libs = os.path.join(self.tmp, "libs")
        env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        os.makedirs(libs)
        open(os.path.join(libs, "a"), "w").close()
        for args in (("init", "-q"), ("add", "a"), ("commit", "-q", "-m", "a"), ("tag", "v1")):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=libs,
                           check=True, capture_output=True, env=env, stdin=subprocess.DEVNULL)
        with open(os.path.join(self.proj, "component.toml"), "w") as f:
            f.write('[consumes]\nlibs = "%s"\n' % tag)
        return libs

    def run_env(self, libs, *args):
        envlog = os.path.join(self.tmp, "envlog")
        env = {**os.environ, "FAKE_LOG": self.log, "KICAD_CLI": self.cli, "FAKE_ENV_LOG": envlog,
               "ODAP_LIBS_DIR": libs}
        r = subprocess.run([sys.executable, TOOL, *args], cwd=self.proj, capture_output=True, text=True, env=env)
        seen = open(envlog).read().split() if os.path.exists(envlog) else []
        return r, seen

    def test_kicad_cli_sees_the_pinned_libs(self):
        libs = self.libs("v1")
        r, seen = self.run_env(libs, "drc", "good.kicad_pcb")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(seen, [libs])

    def test_a_pin_the_checkout_does_not_have_fails_without_kicad(self):
        libs = self.libs("v2")
        r, seen = self.run_env(libs, "erc", "good.kicad_sch")
        self.assertEqual(r.returncode, 1)
        self.assertIn("libs has no tag v2", r.stderr)
        self.assertEqual(self.calls(), [])


class FabPackageChecks(KicadCheck):
    """odw pcb fab runs ERC and DRC through hooks/kicad-check.sh; --check only checks and writes nothing."""

    SCRIPT = [os.path.join(ROOT, "bin", "odw-pcb"), "fab"]

    def run_fab(self, *args):
        env = {**os.environ, "FAKE_LOG": self.log, "KICAD_CLI": self.cli}
        return subprocess.run([*self.SCRIPT, *args], cwd=self.proj, capture_output=True, text=True, env=env)

    def test_check_writes_nothing(self):
        out = os.path.join(self.tmp, "out")
        r = self.run_fab("good.kicad_pro", "--check", "--out", out)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("nothing written", r.stdout)
        self.assertFalse(os.path.exists(out))
        self.assertFalse(os.path.exists(os.path.join(self.proj, "fab")))
        self.assertEqual([c[0] for c in self.calls()], ["sch", "pcb"])

    def test_a_libs_pin_without_its_checkout_stops_the_package(self):
        with open(os.path.join(self.proj, "component.toml"), "w") as f:
            f.write('[consumes]\nlibs = "v1"\n')
        env = {**os.environ, "FAKE_LOG": self.log, "KICAD_CLI": self.cli,
               "ODAP_LIBS_DIR": os.path.join(self.tmp, "no-libs")}
        r = subprocess.run([*self.SCRIPT, "good.kicad_pro", "--check"], cwd=self.proj, capture_output=True, text=True,
                           env=env)
        self.assertEqual(r.returncode, 1)
        self.assertIn("workspace.repo_not_found", r.stderr)
        self.assertEqual(self.calls(), [])

    def test_board_step_inputs_are_checked(self):
        for args in (("--stackup", "missing.toml"), ("--notes", "missing.toml"), ("--variant",)):
            r = self.run_fab("good.kicad_pro", "--check", *args)
            self.assertEqual(r.returncode, 2, args)
            self.assertIn("error input.invalid", r.stderr)
        self.assertEqual(self.calls(), [])

    def test_dry_run_is_check(self):
        out = os.path.join(self.tmp, "out")
        r = self.run_fab("good.kicad_pro", "--dry-run", "--out", out)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("nothing written", r.stdout)
        self.assertFalse(os.path.exists(out))

    def test_check_fails_on_violations(self):
        r = self.run_fab("bad.kicad_pro", "--check")
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("nothing written", r.stdout)


class FabPackageEngine(unittest.TestCase):
    """HL-125, HL-27: odw pcb fab only runs the Python engine, pcb/fab.py, which keeps its usage, messages and
    JSON document; no other entry point is left."""

    WRAPPER = os.path.join(ROOT, "bin", "odw-pcb")
    ENGINE = os.path.join(ROOT, "pcb", "fab.py")

    def engine(self):
        spec = importlib.util.spec_from_file_location("fab", self.ENGINE)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_the_verb_only_runs_the_engine(self):
        with open(self.WRAPPER, encoding="utf-8") as f:
            verb = [x.strip() for x in f.read().splitlines() if x.strip().startswith("fab)")]
        self.assertEqual(len(verb), 1)
        self.assertIn('exec "$ODAP_PYTHON" -P "$here/pcb/fab.py" "$@"', verb[0])
        self.assertFalse(os.path.exists(os.path.join(ROOT, "pcb", "fab-package.sh")))

    def test_help_is_the_usage(self):
        r = subprocess.run([self.WRAPPER, "fab", "--help"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0)
        self.assertTrue(r.stdout.startswith("Build a fab + assembly package for one KiCad project, locally.\n"))
        self.assertIn("Usage: odw pcb fab PROJECT.kicad_pro", r.stdout)
        self.assertIn("Exit status: 0 package written", r.stdout)

    def test_json_strings_escape_as_the_script_did(self):
        jstr = self.engine().jstr
        self.assertEqual(jstr(["a\"b\\c\td\x01\re"]), '"a\\"b\\\\c\\tde"')
        self.assertEqual(jstr(["x", "y z"]), '"x", "y z"')
        self.assertEqual(jstr([]), "")

    def test_usage_errors(self):
        for args, text in ((["--out"], "--out needs a DIR"), (["--frob"], "unknown flag --frob"),
                           ([], "no project file given (PROJECT.kicad_pro)")):
            r = subprocess.run([self.WRAPPER, "fab", *args], capture_output=True, text=True)
            self.assertEqual(r.returncode, 2, args)
            self.assertEqual(r.stderr, f"odw pcb fab: error input.invalid: {text}\n  hint: the usage is in "
                                       "odw pcb fab --help\n  fix: odw pcb fab --help\n")


class FabPackageOut(FabPackageChecks):
    """The package folder is replaced as `rm -rf` replaced it: a symlink there is removed, never followed."""

    def test_a_symlinked_out_is_replaced_not_followed(self):
        target = os.path.join(self.tmp, "elsewhere")
        os.makedirs(target)
        keep = os.path.join(target, "keep.txt")
        open(keep, "w").close()
        out = os.path.join(self.tmp, "out")
        os.symlink(target, out)
        self.run_fab("good.kicad_pro", "--skip-checks", "--out", out + "/")
        self.assertTrue(os.path.exists(keep))
        self.assertEqual(os.listdir(target), ["keep.txt"])
        self.assertFalse(os.path.islink(out))
        self.assertTrue(os.path.isdir(os.path.join(out, "gerbers")))


class FabPackageFlex(FabPackageChecks):
    """Flex mode: a project whose craft configuration says process = "flex" adds pcb/flexfab.py's fab gate."""

    FIX = os.path.join(ROOT, "pcb", "craft", "tests", "fixtures")

    def flex_project(self, name, fixture):
        for ext in (".kicad_pcb", ".craft.toml"):
            shutil.copy(os.path.join(self.FIX, fixture + ext), os.path.join(self.proj, name + ext))
        for ext in (".kicad_pro", ".kicad_sch"):
            open(os.path.join(self.proj, name + ext), "w").close()

    def test_flex_gate_passes(self):
        self.flex_project("flexok", "flex-good")
        r = self.run_fab("flexok.kicad_pro", "--check")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Flex fab gate", r.stdout)

    def test_flex_gate_fails_with_the_items(self):
        self.flex_project("flexno", "flex-bad")
        r = self.run_fab("flexno.kicad_pro", "--check")
        self.assertEqual(r.returncode, 1)
        self.assertIn("CRAFT-208", r.stderr)
        self.assertIn("CRAFT-201", r.stderr)
        self.assertNotIn("nothing written", r.stdout)

    def test_rigid_project_on_a_role_layer_fails(self):
        self.flex_project("rigidflex", "flex-rigid")
        r = self.run_fab("rigidflex.kicad_pro", "--check")
        self.assertEqual(r.returncode, 1)
        self.assertIn("process is rigid", r.stderr)

    def test_unreadable_process_fails_closed(self):
        self.flex_project("broken", "flex-good")
        with open(os.path.join(self.proj, "broken.craft.toml"), "w") as fh:
            fh.write('process = "flexible"\n')
        r = self.run_fab("broken.kicad_pro", "--check")
        self.assertEqual(r.returncode, 1)
        self.assertIn("cannot read the process", r.stderr)
        self.assertEqual(self.calls(), [])

    def test_rigid_project_has_no_flex_gate(self):
        r = self.run_fab("good.kicad_pro", "--check")
        self.assertNotIn("Flex fab gate", r.stdout)


if __name__ == "__main__":
    unittest.main()
