"""The helper lookups of this folder's tools: core/ of the same repository, $ODAP_TOOLS_DIR/core, the tools row.

Run from the repository root: python3 -m unittest tests.test_host_lookup
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

# Tests never inherit a hook's GIT_* variables (HL-64): under pre-commit, git exports GIT_DIR, GIT_INDEX_FILE and
# others, and a fixture's git would act on the repository being committed.
for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Under a pre-commit hook git exports GIT_DIR and others; neither git nor the tools may see them.
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and not k.startswith("ODAP_")}
FAKE_SH = 'cli_fail() { echo "helpers of $FAKE_HOST"; exit 0; }\n'


def fake_core(d, name):
    """The tools root's core/ (HL-71): lib/cli.sh and odw/clikit.py, saying which one they are."""
    os.makedirs(os.path.join(d, "lib"))
    os.makedirs(os.path.join(d, "odw"))
    with open(os.path.join(d, "lib", "cli.sh"), "w") as f:
        f.write(f"FAKE_HOST={name}\n" + FAKE_SH)
    with open(os.path.join(d, "odw", "clikit.py"), "w") as f:
        f.write(f"MARK = {name!r}\n")


def git_init(d):
    subprocess.run(["git", "init", "-q", d], check=True, env=ENV)


def build(tmp, layout, folder, files, host=True):
    """A workspace; returns the folder that holds this checkout's files.

    merged: public/tools, one repository whose folders are core/ and <folder>/, the only row of repos.tsv.
    row: this checkout is a repository of its own (public/other/<folder>), and the workspace's tools row
    (public/tools) holds core/.
    """
    ws = os.path.join(tmp, "ws")
    tools = os.path.join(ws, "public", "tools")
    if layout == "merged":
        mine, rows = os.path.join(tools, folder), ["public/tools\to/tools"]
    else:
        mine, rows = os.path.join(ws, "public", "other", folder), ["public/tools\to/tools", f"public/other/{folder}\to/{folder}"]
    for rel in files:
        os.makedirs(os.path.dirname(os.path.join(mine, rel)), exist_ok=True)
        shutil.copy2(os.path.join(ROOT, rel), os.path.join(mine, rel))
    if host:
        fake_core(os.path.join(tools, "core"), "host")  # the helpers of the tools root are its core/ (HL-71)
    os.makedirs(tools, exist_ok=True)
    git_init(tools)
    if layout == "row":
        git_init(mine)
    with open(os.path.join(ws, "repos.tsv"), "w") as f:
        f.write("path\trepository\n" + "\n".join(rows) + "\n")
    return mine


def run(argv, cwd, env=None):
    return subprocess.run(argv, capture_output=True, text=True, cwd=cwd, env={**ENV, **(env or {})},
                          stdin=subprocess.DEVNULL, timeout=60)

FOLDER = "image"
FILES = ['lib/odapkit.sh', 'bin/odw-security-check']


def probe_sh(mine, env):
    """The helpers lib/odapkit.sh sourced, by a probe tool next to it; None for its own minimal fallback."""
    exe = os.path.join(mine, "bin", "odapkit-probe")
    os.makedirs(os.path.dirname(exe), exist_ok=True)
    with open(exe, "w") as f:
        f.write('#!/bin/sh\n. "$(cd "$(dirname "$0")/.." && pwd)/lib/odapkit.sh"\ncli_fail probe.none "no helpers" - -\n')
    os.chmod(exe, 0o755)
    out = run([exe], mine, env).stdout.strip()
    return out.removeprefix("helpers of ") if out else None


def probe_py(mine, env):
    """The odw.clikit bin/odw-security-check loads; None when it stops with repo.not_found."""
    p = run([sys.executable, "-c", "import importlib.machinery as m; mod = m.SourceFileLoader('sc', 'bin/odw-security-check').load_module(); print(mod._clikit().MARK)"], mine, env)
    return p.stdout.strip() if p.returncode == 0 else None


class ShellHelpers(unittest.TestCase):
    """lib/odapkit.sh: core/ of the same repository first (the merged tools root), then
    $ODAP_TOOLS_DIR/core, then core/ of the tools row of repos.tsv; the former per-folder variable is never read."""

    def found(self, layout, host=True, tools=False, former=False):
        with tempfile.TemporaryDirectory() as tmp:
            mine = build(tmp, layout, FOLDER, FILES, host)
            extra = {}
            if tools:  # ODAP_TOOLS_DIR: a tools root elsewhere, whose core/ holds the helpers (HL-71)
                fake_core(os.path.join(tmp, "troot", "core"), "troot")
                extra["ODAP_TOOLS_DIR"] = os.path.join(tmp, "troot")
            if former:  # the per-folder variable removed in HL-71 phase 4: never read
                fake_core(os.path.join(tmp, "aroot", "core"), "aroot")
                os.makedirs(os.path.join(tmp, "aroot", "host"))
                extra["ODAP_" + "_".join(["TOOLKIT", "HOST", "DIR"])] = os.path.join(tmp, "aroot", "host")
            return probe_sh(mine, extra)

    def test_merged_finds_core_beside_it(self):
        self.assertEqual(self.found("merged"), "host")

    def test_merged_core_beside_it_comes_before_the_tools_root(self):
        self.assertEqual(self.found("merged", tools=True), "host")

    def test_merged_without_core_takes_the_tools_root(self):
        self.assertEqual(self.found("merged", host=False, tools=True), "troot")

    def test_merged_without_core_or_variable_finds_none(self):
        self.assertIsNone(self.found("merged", host=False))

    def test_a_checkout_of_its_own_reads_the_tools_row(self):
        self.assertEqual(self.found("row"), "host")

    def test_the_tools_root_comes_before_the_tools_row(self):
        self.assertEqual(self.found("row", tools=True), "troot")

    def test_the_former_folder_variable_is_not_read(self):
        self.assertIsNone(self.found("merged", host=False, former=True))
        self.assertEqual(self.found("row", former=True), "host")


class SecurityCheck(unittest.TestCase):
    """bin/odw-security-check: core/ of the same repository first (the merged tools root), then
    $ODAP_TOOLS_DIR/core, then core/ of the tools row of repos.tsv; the former per-folder variable is never read."""

    def found(self, layout, host=True, tools=False, former=False):
        with tempfile.TemporaryDirectory() as tmp:
            mine = build(tmp, layout, FOLDER, FILES, host)
            extra = {}
            if tools:  # ODAP_TOOLS_DIR: a tools root elsewhere, whose core/ holds the helpers (HL-71)
                fake_core(os.path.join(tmp, "troot", "core"), "troot")
                extra["ODAP_TOOLS_DIR"] = os.path.join(tmp, "troot")
            if former:  # the per-folder variable removed in HL-71 phase 4: never read
                fake_core(os.path.join(tmp, "aroot", "core"), "aroot")
                os.makedirs(os.path.join(tmp, "aroot", "host"))
                extra["ODAP_" + "_".join(["TOOLKIT", "HOST", "DIR"])] = os.path.join(tmp, "aroot", "host")
            return probe_py(mine, extra)

    def test_merged_finds_core_beside_it(self):
        self.assertEqual(self.found("merged"), "host")

    def test_merged_core_beside_it_comes_before_the_tools_root(self):
        self.assertEqual(self.found("merged", tools=True), "host")

    def test_merged_without_core_takes_the_tools_root(self):
        self.assertEqual(self.found("merged", host=False, tools=True), "troot")

    def test_merged_without_core_or_variable_finds_none(self):
        self.assertIsNone(self.found("merged", host=False))

    def test_a_checkout_of_its_own_reads_the_tools_row(self):
        self.assertEqual(self.found("row"), "host")

    def test_the_tools_root_comes_before_the_tools_row(self):
        self.assertEqual(self.found("row", tools=True), "troot")

    def test_the_former_folder_variable_is_not_read(self):
        self.assertIsNone(self.found("merged", host=False, former=True))
        self.assertEqual(self.found("row", former=True), "host")


if __name__ == "__main__":
    unittest.main()
