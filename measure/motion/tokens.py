"""The design system's motion durations, read live from blackbird's export (ui/export/css/tokens.css:
--motion-duration-fast, -standard and -slow), never restated here. The file is --tokens FILE, else that export in
blackbird's checkout (ODAP_BLACKBIRD_DIR, else the blackbird row of a workspace this user owns: odw.workspace). A
missing file or token is refused with the fix, never replaced by a default. Python 3.11+."""

# SPDX-FileCopyrightText: 2026 The OpenDAP Project
# SPDX-License-Identifier: GPL-3.0-or-later

import os
import re

NAMES = ("fast", "standard", "slow")
EXPORT = os.path.join("ui", "export", "css", "tokens.css")
FIX = "--tokens FILE (blackbird's ui/export/css/tokens.css), or export ODAP_BLACKBIRD_DIR=<blackbird checkout>"
WANTS = ("clikit",)
clikit = None  # bound by motioncli.py


def bind(names):
    """Take the command line's helpers from motioncli.py."""
    globals().update({k: names[k] for k in WANTS})


def default_file():
    """Blackbird's export, or None when no blackbird checkout is found."""
    from odw import workspace
    base = workspace.repo_dir("blackbird", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(str(base), EXPORT) if base else None


def refuse(code, message, hint):
    raise clikit.CliError(code, message, hint, FIX, status=2)


def load(path=None):
    """({name: seconds}, the file read) from `path`, else blackbird's export."""
    path = path or default_file()
    if not path or not os.path.isfile(path):
        refuse("tokens.not_found", f"no motion tokens file{' at ' + path if path else ''}",
               "the durations come from blackbird's export, read live")
    with open(path, encoding="utf-8") as f:
        text = f.read()
    values, missing = {}, []
    for name in NAMES:
        m = re.search(rf"--motion-duration-{name}\s*:\s*([0-9]*\.?[0-9]+)(ms|s)\s*;", text)
        if m:
            values[name] = round(float(m.group(1)) / (1000 if m.group(2) == "ms" else 1), 6)
        else:
            missing.append(f"--motion-duration-{name}")
    if missing:
        refuse("tokens.incomplete", f"{path} has no {', '.join(missing)} in ms or s",
               "the file is blackbird's ui/export/css/tokens.css or one shaped like it")
    return values, path
