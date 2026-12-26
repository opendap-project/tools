"""odw motion analyze and frames: the segments of motion in a recording, their durations against the design system's
tokens, frame pacing and a tracked colour's curve; and the contact sheet of the frames worth looking at. motioncli.py
parses the command line and binds its helpers here; analyze reads the tokens motioncli.py loaded (tokens.py). Python 3.11+."""

# SPDX-FileCopyrightText: 2026 The OpenDAP Project
# SPDX-License-Identifier: GPL-3.0-or-later

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

WANTS = ("die", "run", "TOOL", "ANALYSIS_WIDTH")
die = run = TOOL = ANALYSIS_WIDTH = None  # bound by motioncli.py


def bind(names):
    """Take the command line's helpers (die, run, TOOL) and constants from motioncli.py."""
    globals().update({k: names[k] for k in WANTS})


def probe(path):
    if not os.path.exists(path):
        die(f"no recording at {path}", err="recording.not_found", hint="FILE is a recording made by odw motion record", fix=f"{TOOL} record --help")
    check = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                           capture_output=True, text=True)
    if check.returncode != 0:
        # An MP4 has its index written when recording ends: until then it cannot be read.
        die(f"{path} cannot be read yet: is it still recording? ({check.stderr.strip().splitlines()[-1] if check.stderr.strip() else 'no details'})", 1, err="recording.unreadable", hint="an MP4 is readable once its recording ends", fix=f"ffprobe {path}")
    out = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
               "-of", "csv=p=0", path], text=True).stdout.strip().split(",")
    times = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "frame=pts_time",
                 "-of", "csv=p=0", path], text=True).stdout.split()
    times = [float(t.strip(",")) for t in times if t.strip(",")]
    t0 = times[0] if times else 0.0
    return int(out[0]), int(out[1]), [t - t0 for t in times]


def crop_filter(roi, width, height):
    if not roi:
        return []
    x, y, w, h = (int(round(v)) for v in roi)
    if x < 0 or y < 0 or x + w > width or y + h > height:
        die(f"--roi outside the recording ({width} x {height} pixels)")
    return [f"crop={w - w % 2}:{h - h % 2}:{x}:{y}"]


def frames_raw(path, filters, fmt, width):
    """Every frame, scaled to `width` pixels across, as raw bytes."""
    vf = filters + [f"scale={width}:-2:flags=area"]
    return run(["ffmpeg", "-v", "error", "-i", path, "-vf", ",".join(vf), "-fps_mode", "passthrough",
                "-f", "rawvideo", "-pix_fmt", fmt, "-"]).stdout


def analyze(a):
    width, height, times = probe(a.file)
    filters = crop_filter(a.roi, width, height)
    cw, ch = (int(a.roi[2]), int(a.roi[3])) if a.roi else (width, height)
    gw = min(ANALYSIS_WIDTH, cw - cw % 2)
    gh = int(round(ch * gw / cw / 2)) * 2
    gray = frames_raw(a.file, filters, "gray", gw)
    size = gw * gh
    n = min(len(gray) // size, len(times))
    frames = [gray[i * size:(i + 1) * size] for i in range(n)]
    # Change between frames: the mean absolute difference of their grey levels (0–255).
    energy = [0.0] + [sum(abs(p - q) for p, q in zip(frames[i], frames[i - 1])) / size for i in range(1, n)]
    moving = [e > a.threshold for e in energy]
    # Segments: runs of changing frames; a few still frames inside one (up to 3) are held frames,
    # not an end.
    segments, i = [], 1
    while i < n:
        if not moving[i]:
            i += 1
            continue
        start, last, held, j = i, i, [], i + 1
        while j < n:
            if moving[j]:
                held += [k for k in range(last + 1, j)]
                last = j
            elif j - last > 3:
                break
            j += 1
        segments.append({"start_frame": start - 1, "end_frame": last, "held": held})
        i = last + 1
    report = {"schema": "opendap.motion-analysis/v1", "file": a.file, "frames": n, "seconds": round(times[n - 1], 3) if n else 0,
              "fps": round((n - 1) / times[n - 1], 1) if n > 1 and times[n - 1] > 0 else None, "segments": []}
    tokens = getattr(a, "token_values", None)  # loaded by motioncli.py for analyze; frames needs none
    if tokens:
        report["tokens"] = {"file": a.token_file, "ms": {k: round(v * 1000) for k, v in tokens.items()}}
    track = parse_track(a.track) if a.track else None
    rgb = None
    if track:
        rgb = frames_raw(a.file, filters, "rgb24", gw)
    for k, s in enumerate(segments):
        f0, f1 = s["start_frame"], s["end_frame"]
        dur = times[f1] - times[f0]
        gaps = [times[f + 1] - times[f] for f in range(f0, f1)]
        distinct = f1 - f0 + 1 - len(s["held"])
        seg = {"segment": k, "start": round(times[f0], 3), "end": round(times[f1], 3), "duration_ms": round(dur * 1000),
               "frames": f1 - f0 + 1, "held_frames": len(s["held"]),
               # New pictures a second while it moves: what the eye gets, whatever the sampling.
               "effective_fps": round((distinct - 1) / dur, 1) if dur > 0 else None,
               "longest_interval_ms": round(max(gaps) * 1000, 1) if gaps else 0}
        if tokens:
            nearest = min(tokens, key=lambda t: abs(tokens[t] - dur))
            seg["nearest_token"] = f"{nearest} ({round(tokens[nearest] * 1000)} ms)"
        if track:
            seg["track"] = follow(rgb, gw, gh, track, f0, f1, times)
        report["segments"].append(seg)
    if a.json:
        print(json.dumps(report, indent=2))
        return
    print(f"{a.file}: {n} frames, {report['seconds']} s, {report['fps']} fps")
    print(f"tokens from {a.token_file}: " + ", ".join(f"{k} {v} ms" for k, v in report["tokens"]["ms"].items()))
    if not segments:
        print("no motion above the threshold")
    print("| segment | start s | end s | visible duration ms | nearest token | frames | held | effective fps | longest interval ms |")
    print("|---|---|---|---|---|---|---|---|---|")
    for s in report["segments"]:
        print(f"| {s['segment']} | {s['start']} | {s['end']} | {s['duration_ms']} | {s['nearest_token']} | {s['frames']} | "
              f"{s['held_frames']} | {s['effective_fps']} | {s['longest_interval_ms']} |")
    for s in report["segments"]:
        t = s.get("track")
        if not t:
            continue
        print(f"\nsegment {s['segment']}, tracked colour: {t['summary']}")
        print("| t s | x | y | w | h | progress |")
        print("|---|---|---|---|---|---|")
        for r in t["frames"]:
            print(f"| {r['t']} | {r['box'][0] if r['box'] else '-'} | {r['box'][1] if r['box'] else '-'} | "
                  f"{r['box'][2] if r['box'] else '-'} | {r['box'][3] if r['box'] else '-'} | {r['progress']} |")


def parse_track(text):
    colour, _, tol = text.partition("/")
    if not re.fullmatch(r"#?[0-9a-fA-F]{6}", colour):
        die(f"--track: not RRGGBB: {text}")
    c = int(colour.lstrip("#"), 16)
    return (c >> 16 & 255, c >> 8 & 255, c & 255), int(tol or 24)


def follow(rgb, w, h, track, f0, f1, times):
    """The tracked colour's box per frame of a segment (in the analysis' scaled pixels), and its
    progress from the first box to the last along the axis that moves most."""
    (r, g, b), tol = track
    size = w * h * 3
    boxes = []
    for f in range(f0, f1 + 1):
        px = rgb[f * size:(f + 1) * size]
        xs, ys = [], []
        for i in range(0, len(px), 3):
            if abs(px[i] - r) <= tol and abs(px[i + 1] - g) <= tol and abs(px[i + 2] - b) <= tol:
                p = i // 3
                xs.append(p % w)
                ys.append(p // w)
        boxes.append((min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1) if len(xs) >= 4 else None)
    seen = [x for x in boxes if x]
    rows, summary = [], "not found"
    if len(seen) >= 2:
        a, z = seen[0], seen[-1]
        deltas = [abs(z[i] - a[i]) for i in range(4)]
        axis = deltas.index(max(deltas))
        span = z[axis] - a[axis]
        prog = [None if x is None or span == 0 else round((x[axis] - a[axis]) / span, 3) for x in boxes]
        values = [p for p in prog if p is not None]
        over = max(values) - 1 if values else 0
        back = any(values[i + 1] < values[i] - 0.02 for i in range(len(values) - 1))
        names = "x y w h".split()
        summary = (f"moves along {names[axis]} by {span} px (scaled); "
                   + (f"overshoots by {over:.0%}; " if over > 0.02 else "no overshoot; ")
                   + ("goes back on itself" if back else "monotonic"))
        for f, (x, p) in enumerate(zip(boxes, prog)):
            rows.append({"t": round(times[f0 + f], 3), "box": x, "progress": p})
    else:
        rows = [{"t": round(times[f0 + f], 3), "box": x, "progress": None} for f, x in enumerate(boxes)]
    return {"summary": summary, "frames": rows}


def frames(a):
    width, height, times = probe(a.file)
    if a.at:
        at = [float(t) for t in a.at.split(",")]
    else:
        # The segment's frames, spread: first and last included.
        b = argparse.Namespace(file=a.file, roi=a.roi, track=None, threshold=a.threshold, json=True)
        import io
        import contextlib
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
