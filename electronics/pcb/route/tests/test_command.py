"""Command tests of odw route that need neither KiCad nor Freerouting: report, merge, install with a stub fetch.

Run from electronics/pcb/route: python3 -m unittest discover tests
"""

# SPDX-FileCopyrightText: 2026 The OpenDAP Project
# SPDX-License-Identifier: GPL-3.0-or-later

import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest

for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import install  # noqa: E402

FX = os.path.join(HERE, "fixtures")
TOOL = os.path.join(HERE, "..", "..", "..", "bin", "odw-route")
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def run(*args):
    return subprocess.run([TOOL, *args], capture_output=True, text=True, env=ENV, stdin=subprocess.DEVNULL)


class Report(unittest.TestCase):
    def test_report_json_passes(self):
        r = run("report", os.path.join(FX, "tiny-route.json"), os.path.join(FX, "tiny.toml"), "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual(d["schema"], "opendap.route-report/v1")
        self.assertEqual(d["nets"]["/DDR DQ0"]["vias"], 1)
        self.assertEqual(d["groups"][0]["verdict"], "pass")

    def test_report_fails_on_a_group(self):
        with open(os.path.join(FX, "tiny.toml")) as fh:
            text = fh.read().replace("max_vias = 2", "max_vias = 0")
        with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as fh:
            fh.write(text)
        self.addCleanup(os.remove, fh.name)
        r = run("report", os.path.join(FX, "tiny-route.json"), fh.name)
        self.assertEqual(r.returncode, 1)
        self.assertIn("fail", r.stdout)

    def test_report_fails_on_a_cut_budget(self):
        # the fixture's DQ0 crosses x = 8 on B.Cu once: within a capacity of 1, over a capacity of 0
        cut = ('\n[[cut]]\nname = "wall"\nfrom = [8, 0]\nto = [8, 10]\nreason = "a test wall"\n'
               'capacity = { "B.Cu" = %d }\n')
        for cap, code in ((1, 0), (0, 1)):
            with open(os.path.join(FX, "tiny.toml")) as fh:
                text = fh.read() + cut % cap
            with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as fh:
                fh.write(text)
            self.addCleanup(os.remove, fh.name)
            r = run("report", os.path.join(FX, "tiny-route.json"), fh.name)
            self.assertEqual(r.returncode, code, r.stdout + r.stderr)
            self.assertIn("cut wall", r.stdout)

    def test_bad_profile_exits_2(self):
        with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as fh:
            fh.write('schema = "other"\n')
        self.addCleanup(os.remove, fh.name)
        r = run("report", os.path.join(FX, "tiny-route.json"), fh.name)
        self.assertEqual(r.returncode, 2)
        self.assertIn("profile.invalid", r.stderr)

    def test_unknown_command_exits_2(self):
        self.assertEqual(run("nope").returncode, 2)


class LoadGate(unittest.TestCase):
    def test_suspends_above_high_and_resumes_below_low(self):
        import route
        sent = []

        class P:
            def send_signal(self, s):
                sent.append(s)
        st = {"stopped": False}
        st = route.load_gate(P(), st, 8, 6, load=lambda: (9.0, 0, 0))
        st = route.load_gate(P(), st, 8, 6, load=lambda: (7.0, 0, 0))
        self.assertTrue(st["stopped"])
        st = route.load_gate(P(), st, 8, 6, load=lambda: (5.0, 0, 0))
        self.assertFalse(st["stopped"])
        import signal
        self.assertEqual(sent, [signal.SIGSTOP, signal.SIGCONT])


class StartGate(unittest.TestCase):
    def test_waits_while_the_load_is_high(self):
        import route
        loads = iter([(7.0,), (7.0,), (6.5,), (6.5,), (5.0,)])
        slept = []
        route.wait_for_load(6, load=lambda: next(loads), sleep=slept.append)
        self.assertEqual(slept, [60, 60])


class Merge(unittest.TestCase):
    def test_merge_refuses_mixed_placements(self):
        d = tempfile.mkdtemp()
        a, b = os.path.join(d, "a.json"), os.path.join(d, "b.json")
        for path, dig in ((a, "1"), (b, "2")):
            with open(path, "w") as fh:
                json.dump({"tracks": [], "vias": [], "placement_digest": dig}, fh)
        r = run("merge", os.path.join(d, "m.json"), a, b)
        self.assertEqual(r.returncode, 2)
        self.assertIn("route.mixed", r.stderr)
        with open(b, "w") as fh:
            json.dump({"tracks": [], "vias": [], "placement_digest": "1"}, fh)
        self.assertEqual(run("merge", os.path.join(d, "m.json"), a, b).returncode, 0)


class Install(unittest.TestCase):
    def setUp(self):
        self.cache = tempfile.mkdtemp()
        os.environ["XDG_CACHE_HOME"] = self.cache
        os.environ.pop("ODAP_FREEROUTING", None)
        self.addCleanup(os.environ.pop, "XDG_CACHE_HOME")

    def stub(self, status="downloaded"):
        def fetch(url, dest, sha256=None):
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w:gz") as tf:
                data = b"#!/bin/sh\necho stub\n"
                ti = tarfile.TarInfo("x/freerouting-cli")
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "wb") as fh:
                fh.write(buf.getvalue())
            self.assertEqual(sha256, install.pin()["platform"][install.platform_key()]["sha256"])
            return {"status": status, "path": str(dest)}
        return fetch

    def test_check_reports_missing(self):
        self.assertEqual(install.install(check=True)[0], 1)

    def test_install_unpacks_the_pinned_cli(self):
        if install.platform_key() not in install.pin()["platform"]:
            self.skipTest("no pinned build for this host")
        code, msg = install.install(fetch_fn=self.stub())
        self.assertEqual(code, 0, msg)
        self.assertTrue(os.access(install.binary(), os.X_OK))
        self.assertEqual(install.install(check=True)[0], 0)

    def test_failed_fetch_installs_nothing(self):
        if install.platform_key() not in install.pin()["platform"]:
            self.skipTest("no pinned build for this host")
        code, _ = install.install(fetch_fn=self.stub("hash-mismatch"))
        self.assertEqual(code, 1)
        self.assertFalse(install.binary().exists())

    def test_every_pin_has_a_url_and_a_sha256(self):
        p = install.pin()
        for key, e in p["platform"].items():
            self.assertIn(p["version"], e["url"], key)
            self.assertRegex(e["sha256"], r"^[0-9a-f]{64}$", key)


if __name__ == "__main__":
    unittest.main()
