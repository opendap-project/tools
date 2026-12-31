"""Tests for odw motion's engine (motion/cli.py over record.py, analyze.py and frames.py): its argument parsers and, on a synthetic recording
made with ffmpeg (a 16-pixel red square moving 40 pixels in 200 ms), the analysis and the frames it picks.
tests/cli.sh covers the command-line contract.

Run from the repository root: python3 -m unittest discover tests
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
ENGINE = os.path.join(ROOT, "motion", "cli.py")
EXE = os.path.join(ROOT, "bin", "odw-motion")
TOKENS_CSS = os.path.join(HERE, "fixtures", "tokens.css")
FFMPEG = shutil.which("ffmpeg") and shutil.which("ffprobe")
for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]


def engine():
    spec = importlib.util.spec_from_file_location("motion", ENGINE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Parsers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = engine()

    def assertCliError(self, fn, *args, code="input.invalid"):
        with self.assertRaises(self.m.clikit.CliError) as e:
            fn(*args)
        self.assertEqual(e.exception.code, code)

    def test_box(self):
        self.assertEqual(self.m.box("1,2,30,40"), (1.0, 2.0, 30.0, 40.0))
        self.assertCliError(self.m.box, "1,2,3")
        self.assertCliError(self.m.box, "0,0,0,10")

    def test_parse_track(self):
        self.assertEqual(self.m.parse_track("FF8000"), ((255, 128, 0), 24))
        self.assertEqual(self.m.parse_track("#00ff00/10"), ((0, 255, 0), 10))
        self.assertCliError(self.m.parse_track, "red")

    def test_crop_filter_keeps_even_sizes_inside_the_frame(self):
        self.assertEqual(self.m.crop_filter(None, 64, 48), [])
        self.assertEqual(self.m.crop_filter((2, 4, 31, 21), 64, 48), ["crop=30:20:2:4"])
        self.assertCliError(self.m.crop_filter, (40, 0, 30, 10), 64, 48)

    def test_no_duration_is_restated_here(self):
        self.assertFalse(hasattr(self.m, "TOKENS"))


class Tokens(unittest.TestCase):
    """The durations come from blackbird's export (ui/export/css/tokens.css), read live, or from --tokens FILE."""

    @classmethod
    def setUpClass(cls):
        cls.m = engine()
        cls.tmp = tempfile.mkdtemp()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def css(self, name, text):
        path = os.path.join(self.tmp, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
        return path

    def assertRefused(self, code, *args):
        with self.assertRaises(self.m.clikit.CliError) as e:
            self.m.tokens.load(*args)
        self.assertEqual(e.exception.code, code)
        self.assertIn("--tokens FILE", e.exception.fix)
        return e.exception

    def test_reads_the_durations_in_seconds_from_the_file(self):
        values, path = self.m.tokens.load(TOKENS_CSS)
        self.assertEqual(values, {"fast": 0.090, "standard": 0.210, "slow": 0.330})
        self.assertEqual(path, TOKENS_CSS)

    def test_a_missing_file_is_refused(self):
        self.assertRefused("tokens.not_found", os.path.join(self.tmp, "none.css"))

    def test_a_missing_token_is_refused_by_name(self):
        path = self.css("partial.css", ":root { --motion-duration-fast: 120ms; --motion-duration-slow: 320ms; }")
        self.assertIn("--motion-duration-standard", self.assertRefused("tokens.incomplete", path).message)

    def test_a_value_without_a_time_unit_is_refused(self):
        path = self.css("unitless.css", ":root { --motion-duration-fast: 120; --motion-duration-standard: 200ms;"
                                        " --motion-duration-slow: 320ms; }")
        self.assertRefused("tokens.incomplete", path)

    def test_the_default_is_blackbirds_export(self):
        bb = os.path.join(self.tmp, "blackbird")
        css = self.css("blackbird/ui/export/css/tokens.css", open(TOKENS_CSS).read())
        os.environ["ODAP_BLACKBIRD_DIR"] = bb
        try:
            self.assertEqual(self.m.tokens.load(None), ({"fast": 0.090, "standard": 0.210, "slow": 0.330}, css))
        finally:
            del os.environ["ODAP_BLACKBIRD_DIR"]

    def test_no_export_and_no_file_is_refused(self):
        os.environ["ODAP_BLACKBIRD_DIR"] = os.path.join(self.tmp, "empty")
        try:
            self.assertRefused("tokens.not_found", None)
        finally:
            del os.environ["ODAP_BLACKBIRD_DIR"]


@unittest.skipUnless(FFMPEG, "needs ffmpeg and ffprobe")
class Analysis(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.video = os.path.join(cls.tmp, "move.mkv")
        graph = ("color=c=black:s=64x48:r=50:d=1.2[bg];color=c=0xFF0000:s=16x16:r=50:d=1.2[fg];"
                 "[bg][fg]overlay=x='if(lt(t,0.4),0,if(lt(t,0.6),(t-0.4)*200,40))':y=12,format=yuv444p")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-filter_complex", graph, "-c:v", "ffv1", cls.video], check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def motion(self, *args):
        return subprocess.run([EXE, *args], capture_output=True, text=True, stdin=subprocess.DEVNULL)

    def test_one_segment_of_200_ms(self):
        r = self.motion("analyze", self.video, "--json", "--track", "FF0000", "--tokens", TOKENS_CSS)
        self.assertEqual(r.returncode, 0, r.stderr)
        doc = json.loads(r.stdout)
        self.assertEqual(doc["schema"], "opendap.motion-analysis/v1")
        self.assertEqual((doc["frames"], doc["fps"]), (60, 50.0))
        (seg,) = doc["segments"]
        self.assertEqual((seg["start"], seg["end"], seg["duration_ms"]), (0.4, 0.6, 200))
        self.assertEqual((seg["frames"], seg["held_frames"], seg["effective_fps"]), (11, 0, 50.0))
        self.assertEqual(seg["nearest_token"], "standard (210 ms)")
        self.assertEqual(doc["tokens"], {"file": TOKENS_CSS, "ms": {"fast": 90, "standard": 210, "slow": 330}})
        self.assertIn("no overshoot; monotonic", seg["track"]["summary"])

    def test_still_region_has_no_motion(self):
        r = self.motion("analyze", self.video, "--json", "--roi", "0,32,64,16", "--tokens", TOKENS_CSS)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["segments"], [])

    def test_analyze_refuses_without_tokens(self):
        r = subprocess.run([EXE, "analyze", self.video, "--json"], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, env={**os.environ, "ODAP_BLACKBIRD_DIR": self.tmp})
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertEqual(json.loads(r.stdout)["error"]["code"], "tokens.not_found")

    def test_frames_need_no_tokens(self):
        r = subprocess.run([EXE, "frames", self.video, "--segment", "0", "--count", "2", "--dry-run"],
                           capture_output=True, text=True, stdin=subprocess.DEVNULL,
                           env={**os.environ, "ODAP_BLACKBIRD_DIR": self.tmp})
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_frames_dry_run_writes_nothing(self):
        out = os.path.join(self.tmp, "sheet.png")
        r = self.motion("frames", self.video, "--segment", "0", "--count", "3", "--out", out, "--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(out))

    def test_frames_writes_a_contact_sheet(self):
        out = os.path.join(self.tmp, "sheet2.png")
        r = self.motion("frames", self.video, "--at", "0.3,0.5,0.7", "--width", "32", "--out", out)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(out, "rb") as f:
            self.assertEqual(f.read(8), b"\x89PNG\r\n\x1a\n")


if __name__ == "__main__":
    unittest.main()
