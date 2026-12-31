"""Channel adapters, one module per channel, and their collection: fetcher.py (the cached fetcher), digikey.py,
findchips.py, lcsc.py and keyed.py (the adapters).

Keyless channels, always read:
  digikey    Digi-Key's public search and product pages (the __NEXT_DATA__ JSON they embed)
  findchips  the FindChips aggregator page (Mouser, Newark, Arrow, TTI, Future, TME, RS and
             brokers, each with FindChips' "Authorized Distributor" marker)
  lcsc       the JLCPCB parts API (selectSmtComponentList), which carries LCSC stock and prices

Keyed channels, read only when their variables are set (skipped otherwise, and reported):
  mouser     MOUSER_API_KEY                     Mouser Search API v1 (part number search)
  newark     ELEMENT14_API_KEY                  element14 Product Search API, store www.newark.com
  arrow      ARROW_API_KEY and ARROW_LOGIN      Arrow itemservice v4 (search token)
  tti        TTI_API_KEY                        TTI Search API v1 (keyword search)

A keyed channel's API result replaces what FindChips reported for the same distributor.
"""
import os

from .digikey import digikey, parse_digikey_detail, parse_digikey_listing  # noqa: F401
from .fetcher import DEFAULT_CACHE, FetchError, Fetcher, Refused, now_iso  # noqa: F401
from .findchips import findchips, parse_findchips  # noqa: F401
from .keyed import (arrow_api, element14_api, mouser_api, parse_arrow_api, parse_element14_api,  # noqa: F401
                    parse_mouser_api, parse_tti_api, tti_api)
from .lcsc import JLC_URL, lcsc, parse_jlc  # noqa: F401

KEYED = {
    "mouser": ("MOUSER_API_KEY",),
    "newark": ("ELEMENT14_API_KEY",),
    "arrow": ("ARROW_API_KEY", "ARROW_LOGIN"),
    "tti": ("TTI_API_KEY",),
}
ALL_CHANNELS = ("digikey", "mouser", "newark", "arrow", "tti", "lcsc")


def keyed_available(env=os.environ):
    return {ch: all(env.get(v) for v in vs) for ch, vs in KEYED.items()}


def collect(fetcher, query, patterns, env=os.environ, use_findchips=True):
    """All listings for one candidate. Returns (listings, coverage) where coverage says, per
    matrix channel, how it was read: 'page', 'api', 'findchips', 'skipped: …', 'not read: …' (the host's
    robots.txt refuses it) or 'error: …'."""
    listings, coverage = [], {}
    keyed = keyed_available(env)

    def run(name, how, fn, *args):
        try:
            rows = fn(fetcher, query, patterns, *args)
            coverage[name] = how
            return rows
        except Refused as e:
            coverage[name] = f"not read: {e}"
            return []
        except (FetchError, ValueError, KeyError, TypeError) as e:
            coverage[name] = f"error: {e}"
            return []

    listings += run("digikey", "page", digikey)
    listings += run("lcsc", "api (jlcpcb)", lcsc)
    fc = run("findchips", "page", findchips) if use_findchips else []
    api_rows = {}
    if keyed["mouser"]:
        api_rows["mouser"] = run("mouser", "api", mouser_api, env["MOUSER_API_KEY"])
    if keyed["newark"]:
        api_rows["newark"] = run("newark", "api", element14_api, env["ELEMENT14_API_KEY"])
    if keyed["arrow"]:
        api_rows["arrow"] = run("arrow", "api", arrow_api, env["ARROW_API_KEY"], env["ARROW_LOGIN"])
    if keyed["tti"]:
        api_rows["tti"] = run("tti", "api", tti_api, env["TTI_API_KEY"])
    fc_ok = use_findchips and not str(coverage.get("findchips", "")).startswith(("error", "not read"))
    for ch in ("mouser", "newark", "arrow", "tti"):
        if ch in api_rows and not str(coverage.get(ch, "")).startswith(("error", "not read")):
            listings += api_rows[ch]
            continue
        if fc_ok:
            coverage[ch] = "findchips" + (" (api failed)" if ch in api_rows else "")
        else:
            env_names = " and ".join(KEYED[ch])
            why = coverage.get("findchips", "not used")
            coverage[ch] = f"skipped: no {env_names}; FindChips {why}"
    for r in fc:
        if r.channel == "digikey":       # Digi-Key is read from its own pages
            continue
        if r.channel in api_rows and not str(coverage.get(r.channel, "")).startswith("findchips"):
            continue
        if r.channel == "lcsc":          # LCSC is read from the JLCPCB API
            continue
        listings.append(r)
    coverage.pop("findchips", None)
    return listings, coverage
