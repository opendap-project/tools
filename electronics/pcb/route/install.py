"""odw route install: the pinned Freerouting CLI (freerouting.toml), fetched through the one verified fetch cache.

The tarball goes to ~/.cache/opendap/freerouting/ through core's fetch (sha256-checked), and is unpacked beside it
into freerouting/<version>/; `--check` installs nothing and says whether it is there. Python 3.11, standard library.
"""

# SPDX-FileCopyrightText: 2026 The OpenDAP Project
# SPDX-License-Identifier: GPL-3.0-or-later

import os
import pathlib
import platform
import sys
import tarfile
import tomllib

HERE = pathlib.Path(__file__).resolve().parent
PIN = HERE / "freerouting.toml"


def pin():
    with open(PIN, "rb") as fh:
        return tomllib.load(fh)


def platform_key():
    s = platform.system().lower()
    m = platform.machine().lower()
    m = {"amd64": "x86_64", "arm64": "arm64" if s == "darwin" else "aarch64"}.get(m, m)
    return "%s-%s" % (s, m)


def cache_dir():
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return pathlib.Path(base) / "opendap" / "freerouting"


def binary(version=None):
    """Where the pinned CLI lives once installed (ODAP_FREEROUTING overrides it)."""
    if os.environ.get("ODAP_FREEROUTING"):
        return pathlib.Path(os.environ["ODAP_FREEROUTING"])
    return cache_dir() / (version or pin()["version"]) / "freerouting-cli"


def install(check=False, fetch_fn=None):
    """(status, message): status 0 installed or present, 1 missing or failed."""
    p = pin()
    exe = binary(p["version"])
    if exe.is_file() and os.access(exe, os.X_OK):
        return 0, "Freerouting %s at %s" % (p["version"], exe)
    if check:
        return 1, "Freerouting %s missing: odw route install" % p["version"]
    key = platform_key()
    if key not in p["platform"]:
        return 1, "no pinned Freerouting build for %s" % key
    entry = p["platform"][key]
    tarball = cache_dir() / os.path.basename(entry["url"])
    if fetch_fn is None:
        sys.path.insert(0, str(HERE.parents[2] / "core"))
        from odw.fetch import fetch as fetch_fn  # noqa: E402  the one verified fetch cache (HL-12)
    r = fetch_fn(entry["url"], tarball, sha256=entry["sha256"])
    if r["status"] not in ("cached", "downloaded"):
        return 1, "fetch %s: %s" % (entry["url"], r.get("error", r["status"]))
    dest = exe.parent
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(tarball) as tf:
        members = [m for m in tf.getmembers() if m.isfile() and os.path.basename(m.name) == "freerouting-cli"]
        if len(members) != 1:
            return 1, "the tarball holds no single freerouting-cli"
        data = tf.extractfile(members[0]).read()
    tmp = exe.with_suffix(".part")
    tmp.write_bytes(data)
    tmp.chmod(0o755)
    tmp.replace(exe)
    return 0, "installed Freerouting %s at %s" % (p["version"], exe)


if __name__ == "__main__":
    code, msg = install(check="--check" in sys.argv[1:])
    print(msg, file=sys.stdout if code == 0 else sys.stderr)
    sys.exit(code)
