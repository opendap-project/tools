"""Integration test: a staged run through the pinned Freerouting, on the tiny fixture.

Run from electronics/pcb/route: python3 -m unittest discover tests

Skipped, with the reason, when the pinned Freerouting is not installed (odw route install); with
ODAP_REQUIRE_FREEROUTING=1 a missing Freerouting fails instead, for a gate that must run it.
"""

# SPDX-FileCopyrightText: 2026 The OpenDAP Project
# SPDX-License-Identifier: GPL-3.0-or-later

import os
import re
import sys
import tempfile
import tomllib
import unittest

for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import dsn  # noqa: E402
import install as inst  # noqa: E402
import route  # noqa: E402
import specctra  # noqa: E402

FX = os.path.join(HERE, "fixtures")
# Out-of-stage copper (SIG, outside stage "ddr") on a plane layer and an outer layer, and a through via.
WIRING = {"tracks": [{"net": "SIG", "layer": "In1.Cu", "width_mm": 0.2, "points": [[2, 8], [18, 8]]},
                     {"net": "SIG", "layer": "F.Cu", "width_mm": 0.2, "points": [[2, 2], [18, 2]]}],
          "vias": [{"net": "SIG", "via": "through", "at": [10, 8]}]}
RESULT = re.compile(r"\((\d+) unrouted and (\d+) violations?\)")


class StagedRunThroughFreerouting(unittest.TestCase):
    def setUp(self):
        if not inst.binary().is_file():
            msg = "the pinned Freerouting is not installed (odw route install): %s" % inst.binary()
            if os.environ.get("ODAP_REQUIRE_FREEROUTING") == "1":
                self.fail(msg)
            self.skipTest(msg)

    def test_out_of_stage_copper_stays_out_of_the_plane_net(self):
        # Freerouting 2.6.0 files net-less wiring under the plane net: out-of-stage copper must reach it as
        # keep-outs, so the session holds none of it (under GND or any net), no GND wire, and no violation.
        with open(os.path.join(FX, "tiny.toml"), "rb") as fh:
            p = tomllib.load(fh)
        with open(os.path.join(FX, "tiny.dsn")) as fh:
            t = specctra.parse(fh.read())
        dsn.rewrite(t, p, "ddr", WIRING)
        with tempfile.TemporaryDirectory() as d:
            dsn_path, ses_path, log_path = (os.path.join(d, n) for n in ("t.dsn", "t.ses", "t.log"))
            with open(dsn_path, "w") as fh:
                fh.write(specctra.dump(t))
            self.assertEqual(route.freerouting(dsn_path, ses_path, 5, "512m", 5, log_path), "done")
            with open(ses_path) as fh:
                s = specctra.parse(fh.read())
            with open(log_path) as fh:
                log = fh.read()
        self.assertNotIn("not found", log)
        nets = specctra.kids(specctra.kid(specctra.kid(s, "routes"), "network_out"), "net")
        self.assertEqual([n[1] for n in nets if n[1] in ("GND", "SIG")], [])
        results = RESULT.findall(log)
        self.assertTrue(results, "Freerouting reported no pass result")
        self.assertEqual(int(results[-1][1]), 0, "clearance violations after routing")


if __name__ == "__main__":
    unittest.main()
