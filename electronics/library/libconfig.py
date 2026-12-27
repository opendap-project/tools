"""Where the library generators read their data and write the library: set once, by the command line (library.py)
or a test, before any generator module is imported. There are no defaults: nothing is read outside the two folders
the caller names.

    DATA  the generator data folder: parts/, bga/, lands/, tails/, envelopes.toml (the CRAFT limits:
          tools craft/rules.toml)
    OUT   the library root the outputs are relative to: symbols/, footprints/, generator/models/, generator/bga/
"""
from __future__ import annotations

import os

DATA = None
OUT = None


class NotConfigured(RuntimeError):
    pass


def configure(data, out):
    global DATA, OUT
    DATA, OUT = os.path.abspath(data), os.path.abspath(out)


def data(*parts):
    """A path in the data folder."""
    if DATA is None:
        raise NotConfigured("the library data folder is not set (odw library ... --data DIR)")
    return os.path.join(DATA, *parts)


def out(*parts):
    """A path in the library root."""
    if OUT is None:
        raise NotConfigured("the library root is not set (odw library ... --out DIR)")
    return os.path.join(OUT, *parts)


def inside(path, root):
    """`path`, refused (ValueError) unless it resolves inside `root`: a library, key or footprint name taken from the
    data never writes outside the library root."""
    base = os.path.realpath(root)
    if os.path.commonpath([base, os.path.realpath(path)]) != base:
        raise ValueError(f"{path}: outside the library root {root}")
    return path
