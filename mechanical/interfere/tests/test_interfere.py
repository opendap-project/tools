"""odw mech interfere: the spec, the verdicts and the matrix (plain Python), and one run through FreeCAD on two boxes
written for the test (skipped without freecadcmd)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import cli  # noqa: E402
import report  # noqa: E402

# Tests never inherit a hook's GIT_* variables (HL-64).
for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]

SPEC = {"schema": report.SCHEMA,
        "body": [{"name": "case", "step": "case.step"}, {"name": "board", "step": "b.step", "translate": [0, 0, 1],
                                                          "split": True}],
        "pair": [{"a": "case", "b": "board", "clearance_mm": 0.2}],
        "allow": [{"pair": "case/board", "within": [-1, -1, -1, 1, 1, 1], "reason": "by design"}]}


def m(volume, distance=None, bbox=(5, 5, 5, 6, 6, 6), j=0):
    return {"pair": "case/board", "a": {"index": 0, "bbox": [0] * 6}, "b": {"index": j, "bbox": list(bbox)},
            "volume_mm3": volume, "distance_mm": distance}


class Spec(unittest.TestCase):
    def test_resolve(self):
        job = report.resolve(SPEC, "/base")
        self.assertEqual(job["bodies"]["board"], {"name": "board", "step": "/base/b.step", "translate": [0.0, 0.0, 1.0],
                                                  "split": True})
        self.assertEqual(job["bodies"]["case"]["translate"], [0.0, 0.0, 0.0])
        self.assertEqual(job["pairs"], [{"a": "case", "b": "board", "clearance_mm": 0.2}])
        self.assertEqual(job["min_volume_mm3"], report.MIN_VOLUME)

    def test_refused(self):
        import copy
        for mutate in (lambda s: s.update(schema="x"), lambda s: s["pair"][0].update(b="nope"),
                       lambda s: s["body"].append({"name": "case", "step": "c"}), lambda s: s.update(pair=[]),
                       lambda s: s["allow"][0].update(within=[0, 0])):
            s = copy.deepcopy(SPEC)
            mutate(s)
            with self.subTest(s=s), self.assertRaises(report.SpecError):
                report.resolve(s, "/")


class Verdicts(unittest.TestCase):
    def setUp(self):
        self.job = report.resolve(SPEC, "/")

    def test_rows(self):
        rows = report.verdicts(self.job, [m(2.0, j=1), m(0.0, 0.1, j=2), m(0.0, 0.5, j=3), m(0.0005, 0.0, j=4),
                                          m(3.0, bbox=(-0.5, -0.5, -0.5, 0.5, 0.5, 0.5), j=5)])
        got = [(r["b"]["index"], r["verdict"]) for r in rows]
        self.assertEqual(got, [(5, "allowed"), (1, "fail"), (2, "tight"), (4, "tight")])
        self.assertTrue(rows[0]["reason"].startswith("by design"))

    def test_result_and_markdown(self):
        rows = report.verdicts(self.job, [m(2.0)])
        res = report.result(self.job, rows, {"case": 1, "board": 3})
        self.assertEqual((res["schema"], res["fail"], res["tight"]), (report.RESULT, 1, 0))
        md = report.markdown(res)
        self.assertIn("| case/board | 0 | 0 |", md)
        self.assertIn("1 fail, 0 tight; items: board 3, case 1", md)


class Cli(unittest.TestCase):
    def test_usage(self):
        self.assertEqual(cli.main([]), 2)
        self.assertEqual(cli.main(["nope"]), 2)
        self.assertEqual(cli.main(["interfere"]), 2)
        self.assertEqual(cli.main(["--help"]), 0)
        for bad in (["--threads"], ["--threads", "-1"], ["--threads", "two"]):
            self.assertEqual(cli.main(["interfere", "s.toml"] + bad), 2)

    def test_missing_step(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.toml")
            with open(p, "w") as fh:
                fh.write('schema = "%s"\n[[body]]\nname = "a"\nstep = "a.step"\n[[body]]\nname = "b"\nstep = "b.step"\n'
                         '[[pair]]\na = "a"\nb = "b"\n' % report.SCHEMA)
            self.assertEqual(cli.main(["interfere", p]), 2)


@unittest.skipUnless(os.access(cli.FREECADCMD, os.X_OK), "no freecadcmd")
class FreeCAD(unittest.TestCase):
    """A 10 mm cube against a split body of three boxes: one overlaps it by 1 x 10 x 10 mm, one stands 0.1 mm off,
    one lies wholly inside it (a distance of 0, so the boolean still runs: 8 mm3)."""

    def test_two_boxes(self):
        with tempfile.TemporaryDirectory() as d:
            make = ("import Part\nfrom FreeCAD import Vector\n"
                    "Part.makeBox(10, 10, 10).exportStep(%r)\n"
                    "Part.makeCompound([Part.makeBox(2, 10, 10, Vector(9, 0, 0)),"
                    " Part.makeBox(2, 2, 2, Vector(-2.1, 0, 0)), Part.makeBox(2, 2, 2, Vector(4, 4, 4))])"
                    ".exportStep(%r)\n"
                    % (os.path.join(d, "a.step"), os.path.join(d, "b.step")))
            subprocess.run([cli.FREECADCMD, "-c", make], check=True, capture_output=True)
            spec = os.path.join(d, "s.toml")
            with open(spec, "w") as fh:
                fh.write('schema = "%s"\n[[body]]\nname = "a"\nstep = "a.step"\n[[body]]\nname = "b"\n'
                         'step = "b.step"\nsplit = true\n[[pair]]\na = "a"\nb = "b"\nclearance_mm = 0.2\n'
                         % report.SCHEMA)
            out = os.path.join(d, "r.json")
            self.assertEqual(cli.main(["interfere", spec, "--json", "--report", out]), 1)
            res = json.load(open(out))
            got = sorted((r["verdict"], round(r["volume_mm3"], 1), r["distance_mm"]) for r in res["rows"])
            self.assertEqual(got, [("fail", 8.0, None), ("fail", 100.0, None), ("tight", 0.0, 0.1)])
            self.assertEqual(res["items"], {"a": 1, "b": 3})

    def test_the_worker_holds_occ_to_the_threads_asked(self):
        with tempfile.TemporaryDirectory() as d:
            step = os.path.join(d, "a.step")
            subprocess.run([cli.FREECADCMD, "-c", "import Part\nPart.makeBox(1, 1, 1).exportStep(%r)\n" % step],
                           check=True, capture_output=True)
            job = {"bodies": {"a": {"step": step, "translate": [0, 0, 0], "split": False}}, "pairs": [],
                   "min_volume_mm3": 0.001}
            self.assertEqual(cli.run_worker(dict(job, threads=1))["threads"], 1)
            self.assertEqual(cli.run_worker(dict(job, threads=0))["threads"], 0)


if __name__ == "__main__":
    unittest.main()
