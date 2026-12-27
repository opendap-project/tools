"""The CRAFT limits the generators draw with, read from the craft rules data of the same tools checkout,
electronics/craft/rules.toml (opendap.craft-rules/v1, each rule's [rule.limits]; HL-137). A consumer keeps no copy:
the generators draw with the rules of the tools release it pins. A missing file, schema, rule or limit stops with an
error that names the file and the CRAFT id: there are no defaults.

Needs Python 3.11 or later (tomllib).
"""
from __future__ import annotations

import os
import tomllib

PATH = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "craft", "rules.toml"))
SCHEMA = "opendap.craft-rules/v1"


class CraftLimitError(RuntimeError):
    pass


def load(path=PATH):
    """The limits of the craft rules data: {"CRAFT-nn": {key: value}}, one entry per rule that states limits."""
    try:
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
    except OSError as e:
        raise CraftLimitError(f"{path}: cannot read the CRAFT rules: {e.strerror}") from None
    except tomllib.TOMLDecodeError as e:
        raise CraftLimitError(f"{path}: {e}") from None
    if data.get("schema") != SCHEMA:
        raise CraftLimitError(f"{path}: schema {data.get('schema')!r}, expected {SCHEMA!r}")
    return {r["id"]: r["limits"] for r in data.get("rule", []) if "id" in r and "limits" in r}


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
