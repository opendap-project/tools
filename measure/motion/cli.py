"""odw motion: record motion on screen and measure it (transitions, animations, scrolling).

Usage: odw motion record (--region X,Y,W,H [--screen N] | --qmp SOCKET [--keys QCODE@S,…]) [--seconds S] [--fps F] [--run CMD] [--out FILE] [--dry-run]
       odw motion analyze FILE [--roi X,Y,W,H] [--track RRGGBB[/TOL]] [--threshold T] [--tokens FILE] [--json]
       odw motion frames FILE (--at T,T,… | --segment K [--count N]) [--roi X,Y,W,H] [--width PX] [--out PNG] [--dry-run]
       odw motion --help

  record   records a region of a screen (points from its top-left corner, as a screenshot shows
           them; scaled to the screen's pixels) at its full frame rate, lossless enough to
           measure; --run starts CMD once recording runs (the input that triggers the motion), and
           recording stops --seconds after. Prints the file (default: a temporary .mp4).
           --qmp records a QEMU machine's own display instead (its QMP socket; for the virtual
           T1, opendap emulator's): the frames the guest drew, sampled on a clock (2 ms each), whatever
           windows cover the screen, and without the host's compositor in the chain. QEMU serves
           one QMP client at a time, so the input that triggers the motion goes over the
           recorder's own connection: --keys presses each QEMU key code at its time in the
           recording (volumeup@0.5,volumeup@1.4); a --run command must not use that socket.
  analyze  finds the motion: segments of frames that change, each with its start, end and
           visible duration (frames that change more than --threshold; an easing's slowest tail
           can fall under it, so a curve measures a little short), the nearest design-system
           duration token (fast, standard, slow: read live from blackbird's export,
           ui/export/css/tokens.css, or from --tokens FILE; the report names the file and its
           values), its frames, the frames held inside it, its effective frame rate (new pictures
           a second, whatever the sampling: a held frame at twice the display's rate is the
           sampling, a drop shows as a lower rate)
           and the longest frame interval. --track follows a colour (the focus ring, an accent)
           and gives its box per frame: the curve, whether it overshoots or goes back on itself.
  frames   extracts only the frames worth looking at, cropped to --roi and scaled to --width,
           side by side in one PNG (a contact sheet; the times are printed): --at given times, or
           --count frames spread over segment K (its first and last included).

--dry-run (record, frames) checks the arguments, names the file it would write and records or writes
nothing. analyze --json prints opendap.motion-analysis/v1. Errors carry a dotted code, a hint and a
fix (odw.clikit from the tools root's core/; with --json, also an opendap.error/v1 document on stdout).

Times are in seconds from the recording's start. Needs ffmpeg (env/Brewfile). On macOS
the terminal needs the Screen Recording permission once. The capture is the host's: what it says
of frame pacing covers the whole chain on screen (for the virtual T1: the guest, VNC, the
simulator window, the host's compositor).
"""

# SPDX-FileCopyrightText: 2026 The OpenDAP Project
# SPDX-License-Identifier: GPL-3.0-or-later

import argparse
import os
import subprocess
import sys
import tomllib

ANALYSIS_WIDTH = 160


TOOL = "odw motion"
HERE = os.path.dirname(os.path.abspath(__file__))


def _sibling_host(start):
    """core/ of the same repository when `start` is one of its folders (the merged tools root): the nearest
    folder at or above `start` with a .git is the repository's top, and its core/ holds odw.clikit (HL-71)."""
    d = start = os.path.realpath(start)
    while not os.path.exists(os.path.join(d, ".git")):
        if d == os.path.dirname(d):
            return None
        d = os.path.dirname(d)
    helper = os.path.join(d, "core", "odw", "clikit.py")
    mine = d != start and os.lstat(os.path.join(d, ".git")).st_uid == os.getuid()  # this user's repository only
    if mine and os.path.isfile(helper) and os.stat(helper).st_uid == os.getuid():
        return os.path.join(d, "core")
    return None


def _workspace_rows(d):
    """[(path, owner/name)] of the workspace list in folder `d` that this user owns (its manifest.toml with the
    workspace schema, else its repos.tsv), or None. Read without the helpers: they are what this looks for."""
    import re
    for name in ("manifest.toml", "repos.tsv"):
        f = os.path.join(d, name)
        if not os.path.isfile(f) or os.path.islink(f) or os.lstat(f).st_uid != os.getuid():
            continue
        text = open(f, encoding="utf-8").read()
        if name == "repos.tsv":
            return [tuple(line.split("\t")[:2]) for line in text.splitlines()[1:] if line.count("\t")]
        if re.search(r'^schema\s*=\s*"opendap\.workspace-manifest/v1"', text, re.M):
            return [(re.search(r'^path\s*=\s*"([^"]*)"', t, re.M)[1], re.search(r'^repository\s*=\s*"([^"]*)"', t, re.M)[1])
                    for t in text.split("[[repository]]")[1:]
                    if re.search(r'^path\s*=', t, re.M) and re.search(r'^repository\s*=', t, re.M)]
    return None


def _host_dir():
    """The helpers: core/ of this repository (the merged tools root), else $ODAP_TOOLS_DIR/core (odw sets
    ODAP_TOOLS_DIR), else core/ of the tools row in the workspace manifest (manifest.toml, else repos.tsv)."""
    d = HERE
    sibling = _sibling_host(os.path.join(HERE, ".."))
    if sibling:
        return sibling
    tools = os.environ.get("ODAP_TOOLS_DIR")  # the tools root, which odw exports: its core/ holds the helpers (HL-71)
    if tools and os.path.isfile(os.path.join(tools, "core", "odw", "clikit.py")):
        return os.path.join(tools, "core")
    while d != os.path.dirname(d):
        rows = _workspace_rows(d)
        if rows is not None:
            for path, slug in rows:
                full = os.path.realpath(os.path.join(d, path))  # only a folder inside the workspace
                core = os.path.join(full, "core")
                if slug.split("/")[-1] == "tools" and full.startswith(os.path.realpath(d) + os.sep) \
                        and os.path.isfile(os.path.join(core, "odw", "clikit.py")):
                    return core
            return None
        d = os.path.dirname(d)
    return None


def _clikit():
    host = _host_dir()
    if not host:
        sys.exit(f"{TOOL}: error repo.not_found: no tools checkout\n  hint: its core/odw/clikit.py runs this tool's "
                 "command line\n  fix: export ODAP_TOOLS_DIR=<tools checkout>")
    sys.path.insert(0, host)
    from odw import clikit
    return clikit


clikit = _clikit()
sys.path.insert(0, HERE)  # the engine's modules, however this file was loaded
import analyze as analyze_mod  # noqa: E402
import frames as frames_mod  # noqa: E402
import record as record_mod  # noqa: E402
import tokens  # noqa: E402
from analyze import analyze, crop_filter, follow, parse_track, probe  # noqa: E402,F401
from frames import frames  # noqa: E402,F401
from record import Qmp, record, record_qmp  # noqa: E402,F401


def die(msg, code=2, err="input.invalid", hint="the usage is in odw motion --help", fix=f"{TOOL} --help"):
    """An error with a stable code, a hint and a fix (odw.clikit); exit status `code`."""
    raise clikit.CliError(err, msg, hint, fix, status=code)


def box(text):
    try:
        x, y, w, h = (float(v) for v in text.split(","))
    except ValueError:
        die(f"not X,Y,W,H: {text}")
    if w <= 0 or h <= 0:
        die(f"empty region: {text}")
    return x, y, w, h


def run(argv, **kw):
    return subprocess.run(argv, check=True, capture_output=True, **kw)


def _main(argv):
    tools = tomllib.loads(open(os.path.join(HERE, "..", "tools.toml")).read())["tool"]
    p = clikit.Parser(prog=TOOL, summary=next(t["summary"] for t in tools if t["name"] == "motion"), description=__doc__.split("\n\n", 1)[1],
                      formatter_class=argparse.RawDescriptionHelpFormatter,
                      examples=["odw motion record --region 0,0,400,300 --seconds 2 --dry-run",
                                "odw motion analyze /tmp/motion.mp4 --json"])
    sub = p.add_subparsers(dest="cmd", required=True, parser_class=clikit.Parser)
    r = sub.add_parser("record")
    r.add_argument("--region", type=box)
    r.add_argument("--qmp", help="a QEMU machine's QMP socket: record its display")
    r.add_argument("--keys", help="with --qmp: QEMU key codes pressed at times in the recording, QCODE@S,…")
    r.add_argument("--screen", type=int, default=0)
    r.add_argument("--seconds", type=float, default=2.0)
    r.add_argument("--fps", type=int, default=60)
    r.add_argument("--run", help="command that triggers the motion, started once recording runs")
    r.add_argument("--lead", type=float, default=0.4, help="seconds recorded before --run starts")
    r.add_argument("--out")
    r.add_argument("--dry-run", action="store_true", help="check the arguments and record nothing")
    an = sub.add_parser("analyze")
    an.add_argument("file")
    an.add_argument("--roi", type=box)
    an.add_argument("--track")
    an.add_argument("--threshold", type=float, default=0.6, help="mean grey change that counts as motion")
    an.add_argument("--json", action="store_true")
    an.add_argument("--tokens", metavar="FILE", help="the motion tokens (default: blackbird's ui/export/css/tokens.css)")
    fr = sub.add_parser("frames")
    fr.add_argument("file")
    fr.add_argument("--at")
    fr.add_argument("--segment", type=int, default=0)
    fr.add_argument("--count", type=int, default=6)
    fr.add_argument("--roi", type=box)
    fr.add_argument("--width", type=int, default=200)
    fr.add_argument("--threshold", type=float, default=0.6)
    fr.add_argument("--out")
    fr.add_argument("--dry-run", action="store_true", help="pick the frames and write nothing")
    a = p.parse_args(argv)
    if not all(run_ok(t) for t in ("ffmpeg", "ffprobe")):
        die("needs ffmpeg and ffprobe", 1, err="tool.missing", hint="they come with env/Brewfile",
            fix="brew install ffmpeg")
    if a.cmd == "analyze":
        a.token_values, a.token_file = tokens.load(a.tokens)
    {"record": record, "analyze": analyze, "frames": frames}[a.cmd](a)
    return 0


def _bind():
    for m in (record_mod, analyze_mod, frames_mod, tokens):
        m.bind(globals())


def main(argv=None):
    return clikit.main(TOOL, _main, argv)


def run_ok(tool):
    return any(os.access(os.path.join(d, tool), os.X_OK) for d in os.environ.get("PATH", "").split(os.pathsep))


_bind()  # the modules get die, run and the tokens once everything above is defined
