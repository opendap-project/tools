"""The CRAFT limits the generators draw with, read from craft-limits.toml (opendap.craft-limits/v1).

The file copies each value from its rule's row of the craft standard, with the keys of the standard's rules data
(tools electronics/craft/rules.toml); the shared hook craft-limits-current checks the copy against the tools release
this repository pins and names a CRAFT id that differs. A missing file, schema, rule or limit stops with an error that
names the file and the CRAFT id: there are no defaults.

Needs Python 3.11 or later (tomllib).
"""
from __future__ import annotations

import tomllib

import libconfig

PATH = libconfig.data("craft-limits.toml")
SCHEMA = "opendap.craft-limits/v1"


class CraftLimitError(RuntimeError):
    pass


def load(path=PATH):
    """The [limits] table of a craft-limits file: {"CRAFT-nn": {key: value}}."""
    try:
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
    except OSError as e:
        raise CraftLimitError(f"{path}: cannot read the CRAFT limits: {e.strerror}") from None
    except tomllib.TOMLDecodeError as e:
        raise CraftLimitError(f"{path}: {e}") from None
    if data.get("schema") != SCHEMA:
        raise CraftLimitError(f"{path}: schema {data.get('schema')!r}, expected {SCHEMA!r}")
    return data.get("limits", {})


LIMITS = load()


def limit(rule_id, key, limits=None, path=PATH):
    """One limit of one rule; an error naming the rule and the key if the file does not carry it."""
    limits = LIMITS if limits is None else limits
    try:
        return limits[rule_id][key]
    except (KeyError, TypeError):
        raise CraftLimitError(f"{path}: no {rule_id} {key}") from None


def text_size(height):
    """The (height, stroke) of the CRAFT-02 silk text set entry of that height, in mm."""
    for h, w in limit("CRAFT-02", "text_set_mm"):
        if h == height:
            return h, w
    raise CraftLimitError(f"{PATH}: no CRAFT-02 text_set_mm entry of {height} mm")
