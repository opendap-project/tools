"""The libs envelope a KiCad stock footprint takes when KiCad 10's library ships no 3D model for it.

libs `kicad/generator/envelopes.toml` keys it: an [[envelope]] with `stock = "<Lib>:<Footprint>"` replaces that
footprint's stock model; where one stock land carries parts of several heights, each of its envelopes lists the
parts it fits in `mpns` (a code, or a series prefix ending in `*`), and a part the land's envelopes do not list is
refused. A board generator writes
model_for()'s path in place of the stock model; KiCad resolves ${OPENDAP_KICAD_3DMODELS} to libs' kicad/3dmodels.

Used by the OpenDAP boards' generators (through their pinned tools checkout) and by odw library kigen, which
validates the keys. Standard library only.
"""

from __future__ import annotations

import os
import tomllib

LIB_MODEL = "${OPENDAP_KICAD_3DMODELS}/%s.3dshapes/%s.step"


def load(libs_dir: str) -> list[dict]:
    """The [[envelope]] entries of a libs checkout's envelopes.toml."""
    with open(os.path.join(libs_dir, "kicad", "generator", "envelopes.toml"), "rb") as fh:
        return tomllib.load(fh).get("envelope", [])


def validate(entries: list[dict]) -> None:
    """Raise ValueError on a `stock` / `mpns` key a generator could not resolve to one envelope."""
    by_stock: dict[str, list[dict]] = {}
    for e in entries:
        stock, mpns = e.get("stock"), e.get("mpns")
        if mpns is not None and not stock:
            raise ValueError("envelope %s: mpns without stock" % e.get("name"))
        if stock is None:
            continue
        if not isinstance(stock, str) or stock.count(":") != 1 or not all(stock.split(":")):
            raise ValueError("envelope %s: stock must be a footprint id <Lib>:<Footprint>" % e.get("name"))
        if mpns is not None and (not isinstance(mpns, list) or not mpns or not all(isinstance(m, str) and m for m in mpns)):
            raise ValueError("envelope %s: mpns must list part numbers" % e.get("name"))
        by_stock.setdefault(stock, []).append(e)
    for stock, es in by_stock.items():
        keyed = [e for e in es if e.get("mpns")]
        if len(es) > 1 and len(keyed) != len(es):
            raise ValueError("%s: several envelopes, so each must list its mpns" % stock)
        seen: list[tuple[str, str]] = []
        for e in keyed:
            for m in e["mpns"]:
                if m.endswith("*") and len(m) < 2:
                    raise ValueError("%s: %s: a series prefix needs characters before the *" % (stock, e["name"]))
                for other, name in seen:
                    if _overlap(m, other):
                        raise ValueError("%s: %s (%s) and %s (%s) match the same parts" % (stock, m, e["name"], other, name))
                seen.append((m, e["name"]))


def _matches(pattern: str, mpn: str) -> bool:
    return mpn.startswith(pattern[:-1]) if pattern.endswith("*") else mpn == pattern


def _overlap(a: str, b: str) -> bool:
    """Whether some part number matches both patterns."""
    pa, pb = a.rstrip("*"), b.rstrip("*")
    if a.endswith("*") and b.endswith("*"):
        return pa.startswith(pb) or pb.startswith(pa)
    if a.endswith("*"):
        return b.startswith(pa)
    if b.endswith("*"):
        return a.startswith(pb)
    return a == b


def model_for(libs_dir: str, fpid: str, mpn: str = "") -> str | None:
    """The envelope path that replaces fpid's missing stock model, or None (the footprint keeps its own)."""
    entries = load(libs_dir)
    validate(entries)
    es = [e for e in entries if e.get("stock") == fpid]
    if not es:
        return None
    if len(es) == 1 and not es[0].get("mpns"):
        return LIB_MODEL % (es[0]["key"], es[0]["name"])
    for e in es:
        if any(_matches(m, mpn) for m in e["mpns"]):
            return LIB_MODEL % (e["key"], e["name"])
    raise ValueError("%s: no envelope lists %r (libs envelopes.toml mpns)" % (fpid, mpn))
