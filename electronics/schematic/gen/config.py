"""What one generator run draws for: the project's identity, its rails, its parts catalog and its libraries.

A board plugin builds a Config and passes it to configure() before it draws anything; every engine module
reads it through get() when it writes, so nothing board-specific is held in the engine's own names.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class Libraries:
    """Where the symbols and footprints come from (library.py, files.py).

    kicad_dir: OpenDAP libs `kicad/` (its symbols/ and footprints/ folders, every library listed);
    stock_dir: KiCad's stock symbol folder; stock: the stock symbol libraries used, in table order;
    local: the project-local library's nickname, its symbols at local_symbols (written by the plugin);
    fp_stock: KiCad's stock footprint libraries in the footprint table; second_sources: the second source
    the board's BOM names per libs symbol, set on every placed part of that symbol.
    """
    kicad_dir: str
    stock_dir: str
    stock: list[str]
    local: str
    local_symbols: str
    fp_stock: list[str] = field(default_factory=list)
    second_sources: dict[str, str] = field(default_factory=dict)


@dataclass
class Config:
    """One project's settings.

    project: the KiCad project name (instance paths, .kicad_pro); namespace: the UUID namespace every
    item's uuid is derived from; date, rev, holder: the title block; rails: the power nets drawn as power
    symbols (the order is kept); catalog: an object with `parts` (key -> dict with kind, value, spec),
    `fields(key, block, **extra)` and `compact(key, block, top, bottom)`; on_place(block, ref, fields,
    value): the fields a placed part keeps, after the board's own swaps (None: unchanged);
    layout_debug: print where the layout helpers put each group.
    """
    project: str
    namespace: uuid.UUID
    date: str
    rev: str
    holder: str
    rails: list[str]
    libraries: Libraries
    catalog: Any = None
    on_place: Callable[[str, str, dict, str], dict] | None = None
    layout_debug: bool = False


_current: Config | None = None


def configure(cfg: Config) -> Config:
    """Make cfg the run's configuration and load its libraries."""
    global _current
    _current = cfg
    from . import library
    library.setup(cfg.libraries)
    return cfg


def get() -> Config:
    if _current is None:
        raise RuntimeError("schematic generator: configure() was not called")
    return _current


def rails() -> list[str]:
    return get().rails
