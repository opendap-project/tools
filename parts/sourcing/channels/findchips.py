"""FindChips, keyless: the aggregator page, one block per distributor with its "Authorized Distributor" marker."""
import html
import json
import re
import urllib.parse

from ..model import Listing, matches, parse_money, parse_qty


# FindChips distributor names mapped onto the matrix channels; the others keep "findchips:<name>".
FINDCHIPS_CHANNELS = {
    "mouser electronics": "mouser",
    "newark": "newark",
    "arrow electronics": "arrow",
    "tti": "tti",
    "tti, inc.": "tti",
    "digi-key": "digikey",
    "digikey": "digikey",
    "lcsc": "lcsc",
    "tme": "tme",
    "future electronics": "future",
    "rs": "rs",
    "farnell": "farnell",
    "avnet": "avnet",
}


# Franchised distributors whose FindChips block does not always carry the marker. FindChips' marker
# is per distributor, not per product line; the matrix says so (docs/specs/sourcing-matrix.md).
KNOWN_FRANCHISED = {"newark", "mouser electronics", "digi-key", "digikey", "arrow electronics", "tti",
                    "tti, inc.", "future electronics", "tme", "rs", "farnell", "avnet"}


# The makers' own stores as FindChips names them, with the manufacturer names their listings carry. Only these
# count as the maker (an authorized source): a name that merely ends in "Direct" proves nothing.
MAKER_STORES = {
    "coilcraft direct": {"coilcraft", "coilcraft inc", "coilcraft, inc."},
}


def maker_direct(seller, manufacturer):
    """The maker's own store selling its own parts ("Coilcraft Direct" listing Coilcraft): authorized."""
    names = MAKER_STORES.get(seller.lower().strip())
    return bool(names) and manufacturer.lower().strip() in names


def parse_findchips(text, fetched=""):
    """Every result row on a FindChips search page, grouped under its distributor block."""
    out = []
    blocks = re.split(r'<div id="list\d+" class="distributor-results', text)
    for block in blocks[1:]:
        name_m = re.search(r'data-distributor_name="([^"]*)"', block)
        if not name_m:
            continue
        name = html.unescape(name_m.group(1))
        h2 = re.search(r"<h2 class=\"distributor-title\">(.*?)</h2>", block, re.S)
        authorized = bool(h2 and "Authorized Distributor" in html.unescape(h2.group(1))) \
            or name.lower() in KNOWN_FRANCHISED
        channel = FINDCHIPS_CHANNELS.get(name.lower(), "findchips:" + name)
        for m in re.finditer(r"<tr data-id[^>]*>", block):
            attrs = {k: html.unescape(v) for k, v in re.findall(r'data-([a-z_]+)="([^"]*)"', m.group(0))}
            mpn = attrs.get("mfrpartnumber", "")
            if not mpn:
                continue
            breaks = {}
            try:
                for q, cur, p in json.loads(attrs.get("price") or "[]"):
                    q, p = parse_qty(q), parse_money(p)
                    if q and p is not None and cur == "USD":
                        breaks[q] = min(p, breaks.get(q, p))
            except (ValueError, TypeError):
                pass
            stock = parse_qty(attrs.get("instock") if attrs.get("instock") not in (None, "") else attrs.get("stock"))
            out.append(Listing(
                channel=channel, seller=name, authorized=authorized or maker_direct(name, attrs.get("mfr", "")),
                mpn=mpn,
                manufacturer=attrs.get("mfr", ""), stock=stock, breaks=sorted(breaks.items()),
                sku=attrs.get("distino", ""), source="findchips", fetched=fetched,
                url=""))
    return out


def findchips(fetcher, query, patterns):
    url = "https://www.findchips.com/search/" + urllib.parse.quote(query)
    text, fetched, _ = fetcher.get(url, headers={"Accept": "text/html"})
    rows = parse_findchips(text, fetched)
    for r in rows:
        r.url = url
    return [r for r in rows if matches(r.mpn, patterns)]
