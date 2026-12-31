"""odw motion frames: the contact sheet of the frames worth looking at, at given times or spread over a segment
analyze finds. cli.py parses the command line and binds its helpers here. Python 3.11+."""

# SPDX-FileCopyrightText: 2026 The OpenDAP Project
# SPDX-License-Identifier: GPL-3.0-or-later

import argparse
import contextlib
import io
import json
import sys
import tempfile

from analyze import analyze, crop_filter, probe

WANTS = ("die", "run", "TOOL")
die = run = TOOL = None  # bound by cli.py


def bind(names):
    """Take the command line's helpers (die, run, TOOL) from cli.py."""
    globals().update({k: names[k] for k in WANTS})


def frames(a):
    width, height, times = probe(a.file)
    if a.at:
        at = [float(t) for t in a.at.split(",")]
    else:
        # The segment's frames, spread: first and last included.
        b = argparse.Namespace(file=a.file, roi=a.roi, track=None, threshold=a.threshold, json=True)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            analyze(b)
        segs = json.loads(buf.getvalue())["segments"]
        if a.segment >= len(segs):
            die(f"no segment {a.segment} (found {len(segs)})", err="segment.not_found", hint="segments are numbered from 0 by analyze", fix=f"{TOOL} analyze {a.file}")
        s = segs[a.segment]
        n = max(2, a.count)
        at = [s["start"] + (s["end"] - s["start"]) * i / (n - 1) for i in range(n)]
    # The frame shown at each time: the last one that started at or before it.
    picks = [max([i for i, t in enumerate(times) if t <= x + 1e-6] or [0]) for x in at]
    vf = crop_filter(a.roi, width, height) + [f"scale={a.width}:-2:flags=lanczos"]
    if a.dry_run:
        print(f"{TOOL}: would write {len(set(picks))} frames side by side to {a.out or 'a temporary .png'}", file=sys.stderr)
        return
    out = a.out or tempfile.NamedTemporaryFile(prefix="motion-sheet-", suffix=".png", delete=False).name
    select = "+".join(f"eq(n\\,{p})" for p in picks)
    # Picked frames in time order, side by side; repeats (a held frame) kept once.
    unique = sorted(set(picks))
    run(["ffmpeg", "-v", "error", "-y", "-i", a.file, "-vf",
         ",".join([f"select='{select}'"] + vf + [f"tile={len(unique)}x1:padding=4:color=white"]),
         "-fps_mode", "passthrough", "-frames:v", "1", out])
    print(out)
    print("left to right: " + ", ".join(f"{times[p]:.3f} s (frame {p})" for p in unique))
