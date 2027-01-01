"""odw render's SVG adapter: a drawing sheet as PDF, through librsvg's `rsvg-convert` ($ODAP_RSVG_CONVERT, else
the first `rsvg-convert` on PATH).

The sheet keeps its own size (the SVG's width and height); a `pages` list adds sheets after `path`, one page each, in
one PDF; `SOURCE_DATE_EPOCH` fixes cairo's creation date, and
normalize.pdf rewrites any date left, so the same SVG gives the same bytes on the same librsvg and fonts.
"""
import os
import shutil
import subprocess

import normalize
from kicad_render import Unavailable, _run

EPOCH = "946684800"        # 2000-01-01, normalize.FIXED_DATE


def rsvg_convert():
    """The program, or None when there is none: a path in $ODAP_RSVG_CONVERT that is not executable is none."""
    env = os.environ.get("ODAP_RSVG_CONVERT")
    if env:
        return env if os.access(env, os.X_OK) else None
    return shutil.which("rsvg-convert")


def _version(cmd):
    r = subprocess.run([cmd, "--version"], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
    words = (r.stdout or r.stderr).split()
    return words[2] if len(words) > 2 and words[:2] == ["rsvg-convert", "version"] else None


def _pages(src):
    return [src["path"]] + list(src.get("pages", []))


class Svg:
    type = "svg"
    extensions = (".svg",)
    defaults = {}
    optional = ("pages",)      # more sheets after `path`, one PDF page each, in order; absent from the options hash

    def check_options(self, src):
        pages = src.get("pages", [])
        if not isinstance(pages, list) or not pages and "pages" in src:
            return "pages is a non-empty list of .svg paths"
        for q in pages:
            if not (isinstance(q, str) and q.endswith(".svg") and not os.path.isabs(q) and
                    ".." not in q.replace("\\", "/").split("/")):
                return "pages: %r is not a .svg path inside the component" % (q,)
        return None

    def program(self):
        cmd = rsvg_convert()
        return ("rsvg-convert", _version(cmd)) if cmd else None

    def inputs(self, comp, src):
        return {p: os.path.join(comp, p) for p in _pages(src)}

    def generate(self, comp, src, work):
        cmd = rsvg_convert()
        if not cmd:
            raise Unavailable("rsvg-convert not found (install librsvg: env/Brewfile, or set ODAP_RSVG_CONVERT)")
        pdf = os.path.join(work, "sheet.pdf")
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        _run([cmd, "--format=pdf", "--output", pdf] + [os.path.join(comp, p) for p in _pages(src)],
             {**env, "SOURCE_DATE_EPOCH": EPOCH})
        return {src["name"] + ".pdf": normalize.pdf(normalize.read_bytes(pdf))}
