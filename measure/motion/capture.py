"""odw motion record: a region of the host's screen (macOS, avfoundation) or a QEMU machine's own display over QMP,
encoded near lossless for measuring. motioncli.py parses the command line and binds its helpers here. Python 3.11+."""

# SPDX-FileCopyrightText: 2026 The OpenDAP Project
# SPDX-License-Identifier: GPL-3.0-or-later

import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time

WANTS = ("die", "run", "TOOL")
die = run = TOOL = None  # bound by motioncli.py


def bind(names):
    """Take the command line's helpers (die, run, TOOL) and constants from motioncli.py."""
    globals().update({k: names[k] for k in WANTS})


def screens():
    """Each screen's size in points and its scale (macOS), in the system's order."""
    js = ("ObjC.import('AppKit'); var s = $.NSScreen.screens, o = [];"
          "for (var i = 0; i < s.count; i++) { var f = s.objectAtIndex(i).frame;"
          " o.push(f.size.width + ' ' + f.size.height + ' ' + s.objectAtIndex(i).backingScaleFactor) }; o.join('\\n')")
    out = run(["osascript", "-l", "JavaScript", "-e", js], text=True).stdout
    return [tuple(float(v) for v in line.split()) for line in out.split("\n") if line.strip()]


def capture_device(n):
    """avfoundation's index of screen n (its devices list the cameras first)."""
    out = subprocess.run(["ffmpeg", "-hide_banner", "-f", "avfoundation", "-list_devices", "true", "-i", ""],
                         capture_output=True, text=True).stderr
    found = [int(m.group(1)) for m in re.finditer(r"\[(\d+)\] Capture screen \d+", out)]
    if n >= len(found):
        die(f"no screen {n} (screens: {len(found)})", err="screen.not_found", hint="screens are numbered from 0", fix="system_profiler SPDisplaysDataType")
    return found[n]


def record(a):
    if a.qmp:
        return record_qmp(a)
    if not a.region:
        die("record needs --region or --qmp")
    if sys.platform != "darwin":
        die("record runs on macOS (avfoundation); on Linux record with ffmpeg's x11grab or kmsgrab", err="platform.unsupported", hint="on Linux, --qmp records a QEMU machine's display", fix=f"{TOOL} record --qmp SOCKET")
    sc = screens()
    if a.screen >= len(sc):
        die(f"no screen {a.screen} (screens: {len(sc)})", err="screen.not_found", hint="screens are numbered from 0", fix="system_profiler SPDisplaysDataType")
    sw, sh, scale = sc[a.screen]
    x, y, w, h = a.region
    if x < 0 or y < 0 or x + w > sw or y + h > sh:
        die(f"region outside screen {a.screen} ({sw:g} x {sh:g} points)")
    # Pixels, even (the encoder's chroma needs it).
    px = [int(round(v * scale)) for v in (x, y, w, h)]
    px[2] -= px[2] % 2
    px[3] -= px[3] % 2
    if a.dry_run:
        print(f"{TOOL}: would record {w:g}x{h:g} points of screen {a.screen} for {a.seconds:g} s at {a.fps} fps to "
              f"{a.out or 'a temporary .mp4'}" + (f", running {a.run!r}" if a.run else ""), file=sys.stderr)
        return
    out = a.out or tempfile.NamedTemporaryFile(prefix="motion-", suffix=".mp4", delete=False).name
    argv = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "avfoundation", "-capture_cursor", "0",
            "-framerate", str(a.fps), "-pixel_format", "nv12", "-i", f"{capture_device(a.screen)}:none",
            "-t", str(a.seconds), "-vf", f"crop={px[2]}:{px[3]}:{px[0]}:{px[1]}",
            # Every frame a key frame, near lossless: exact seeking and honest differences.
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "8", "-g", "1", "-pix_fmt", "yuv444p",
            "-fps_mode", "passthrough", out]
    p = subprocess.Popen(argv, stderr=subprocess.PIPE, text=True)
    if a.run:
        time.sleep(a.lead)
        # Its words as given, never through a shell.
        subprocess.run(shlex.split(a.run))
    err = p.communicate()[1]
    if p.returncode != 0:
        die(f"ffmpeg failed: {err.strip()}", 1, err="ffmpeg.failed", hint="on macOS the terminal needs the Screen Recording permission", fix="open \"x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture\"")
    print(out)


class Qmp:
    """QEMU's QMP: line-delimited JSON over a UNIX socket."""

    def __init__(self, path):
        import socket
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.connect(path)
        self.f = self.sock.makefile("rw")
        self.read()
        self.cmd("qmp_capabilities")

    def read(self):
        while True:
            msg = json.loads(self.f.readline())
            if "event" not in msg:
                return msg

    def cmd(self, name, **args):
        self.f.write(json.dumps({"execute": name, "arguments": args}) + "\n")
        self.f.flush()
        reply = self.read()
        if "error" in reply:
            die(f"QMP {name}: {reply['error']['desc']}", 1, err="qmp.refused", hint="QEMU refused the command; QMP serves one client at a time", fix="odap-vdev status")
        return reply.get("return")


def record_qmp(a):
    """The machine's display, sampled every 1/fps seconds on a deadline (not after the last frame:
    the rate holds), each dump read back and piped to the encoder."""
    if a.dry_run:
        if not os.path.exists(a.qmp):
            die(f"no QMP socket at {a.qmp}", err="qmp.not_found", hint="a running QEMU machine serves it", fix="odap-vdev status")
        print(f"{TOOL}: would record the display behind {a.qmp} for {a.seconds:g} s at {a.fps} fps to "
              f"{a.out or 'a temporary .mp4'}", file=sys.stderr)
        return
    q = Qmp(a.qmp)
    out = a.out or tempfile.NamedTemporaryFile(prefix="motion-", suffix=".mp4", delete=False).name
    tmp = tempfile.mkdtemp(prefix="motion-")
    dump = os.path.join(tmp, "frame.ppm")
    enc = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "image2pipe", "-c:v", "ppm",
                            "-framerate", str(a.fps), "-i", "-", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "8",
                            "-g", "1", "-pix_fmt", "yuv444p", out], stdin=subprocess.PIPE)
    trigger = None
    keys = []
    for k in (a.keys or "").split(","):
        if k.strip():
            code, _, at = k.partition("@")
            try:
                keys.append([float(at), code.strip(), "down"])
            except ValueError:
                die(f"--keys: not QCODE@SECONDS: {k}")
    keys = sorted(keys + [[t + 0.06, c, "up"] for t, c, _ in keys])
    step = 1.0 / a.fps
    start = time.monotonic()
    late = 0
    n = int(a.seconds * a.fps)
    for i in range(n):
        due = start + i * step
        wait = due - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        elif wait < -step:
            late += 1
        if trigger is None and a.run and time.monotonic() - start >= a.lead:
            trigger = subprocess.Popen(shlex.split(a.run))
        while keys and time.monotonic() - start >= keys[0][0]:
            _, code, edge = keys.pop(0)
            q.cmd("input-send-event", events=[{"type": "key", "data": {"down": edge == "down", "key": {"type": "qcode", "data": code}}}])
        q.cmd("screendump", filename=dump, format="ppm")
        with open(dump, "rb") as f:
            enc.stdin.write(f.read())
    enc.stdin.close()
    enc.wait()
    if trigger:
        trigger.wait()
    os.remove(dump)
    os.rmdir(tmp)
    if enc.returncode != 0:
        die("ffmpeg failed to encode the frames", 1, err="ffmpeg.failed", hint="the encoder's message is above", fix="ffmpeg -version")
    if late:
        print(f"odw motion: {late} of {n} samples late by more than a frame: lower --fps", file=sys.stderr)
    print(out)
