"""Where KiCad is: the one kicad-cli locator of every tool (HL-11). Python 3.9 (KiCad's), standard library only.

kicad-cli is $KICAD_CLI when set, else KiCad.app's ($KICAD_APP, default /Applications/KiCad/KiCad.app), else the
first kicad-cli on PATH. Shell tools use cli_kicad in electronics/lib/cli.sh, which follows the same order.
"""
import os
import shutil

DEFAULT_APP = "/Applications/KiCad/KiCad.app"
MISSING = "kicad-cli not found (install KiCad 10 or set KICAD_CLI)"


def app():
    """KiCad.app: $KICAD_APP, else the default install."""
    return os.environ.get("KICAD_APP") or DEFAULT_APP


def cli():
    """The kicad-cli to run, or None when there is none."""
    if os.environ.get("KICAD_CLI"):
        return os.environ["KICAD_CLI"]
    for c in (os.path.join(app(), "Contents", "MacOS", "kicad-cli"), shutil.which("kicad-cli")):
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None
