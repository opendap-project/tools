"""Digi-Key, keyless: its public search and product pages (the __NEXT_DATA__ JSON they embed)."""
import json
import re
import urllib.parse

from ..model import Listing, matches, parse_money, parse_qty
from .fetcher import FetchError


def _next_data(text):
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(1))["props"]["pageProps"]["envelope"]["data"]
    except (ValueError, KeyError, TypeError):
        return None


def parse_digikey_listing(text, fetched="", base="https://www.digikey.com"):
    """Rows of a Digi-Key search/filter page. Prices are the tiers the listing shows (often only
    the first three); parse_digikey_detail gives the full table."""
    data = _next_data(text)
    if not data:
        return [], "no product data on the page (layout change or bot check)"
    if "priceQuantity" in data:      # the search went straight to a product page
        one = parse_digikey_detail(text, fetched, base)
        return ([one] if one else []), ""
    out = []
    for row in data.get("products") or []:
        cells = {c.get("analyticsTag"): c.get("value") for c in row if isinstance(c, dict)}
        prod = cells.get("tr-product") or {}
        mpn = prod.get("productNumber")
        if not mpn:
            continue
        qty = None
        for q in cells.get("tr-qtyAvailable") or []:
            qty = (qty or 0) + (parse_qty(q.get("quantity")) or 0)
        breaks = {}
        for u in cells.get("tr-unitPrice") or []:
            for t in u.get("mergedPricingTiers") or []:
                q, p = parse_qty(t.get("brkQty")), parse_money(t.get("unitPrice"))
                if q and p is not None:
                    breaks[q] = min(p, breaks.get(q, p))
        status = (cells.get("tr-productstatus") or {}).get("value", "")
        mfr = ((prod.get("manufacturer") or {}).get("value") or {}).get("label", "")
        compare = cells.get("compare") or {}
        out.append(Listing(
            channel="digikey", seller="Digi-Key", authorized=True, mpn=mpn, manufacturer=mfr,
            stock=qty, breaks=sorted(breaks.items()), lifecycle=status,
            url=base + prod.get("detailUrl", ""), sku=compare.get("productNumber", ""),
            source="digikey page", fetched=fetched))
    return out, ""


def parse_digikey_detail(text, fetched="", base="https://www.digikey.com"):
    data = _next_data(text)
    if not data or "priceQuantity" not in data:
        return None
    ov = data.get("productOverview") or {}
    status = ""
    for a in (data.get("productAttributes") or {}).get("attributes") or []:
        if a.get("label") == "Part Status" and a.get("values"):
            status = a["values"][0].get("value", "")
    stock = None
    for m in data.get("messages") or []:
        mm = re.search(r"In-Stock:\s*([\d,]+)", m.get("message", ""))
        if mm:
            stock = parse_qty(mm.group(1))
    breaks = {}
    packs = set()
    for t in data.get("quantityTable") or []:
        q, p = parse_qty(t.get("breakQty")), parse_money(t.get("unitPrice"))
        packs.add(t.get("packaging", ""))
        if q and p is not None:
            breaks[q] = min(p, breaks.get(q, p))
    if not breaks:
        for pr in (data.get("priceQuantity") or {}).get("pricing") or []:
            packs.add(pr.get("packaging", ""))
            for t in pr.get("mergedPricingTiers") or []:
                q, p = parse_qty(t.get("brkQty")), parse_money(t.get("unitPrice"))
                if q and p is not None:
                    breaks[q] = min(p, breaks.get(q, p))
    notes = []
    if data.get("isBackOrderAllowed") is False and not stock:
        notes.append("no backorders")
    if data.get("isMarketplaceOnly"):
        notes.append("marketplace only")
    numbers = ((ov.get("digikeyProductNumbers") or {}).get("value") or [{}])
    return Listing(
        channel="digikey", seller="Digi-Key", authorized=not data.get("isMarketplaceOnly"),
        mpn=ov.get("manufacturerProductNumber", ""), manufacturer=ov.get("manufacturer", ""),
        stock=stock, breaks=sorted(breaks.items()), lifecycle=status,
        url="", sku=numbers[0].get("value", "") if numbers else "",
        source="digikey page", fetched=fetched,
        note="; ".join(notes + ([f"packaging: {', '.join(sorted(p for p in packs if p))}"] if packs else [])))


def digikey(fetcher, query, patterns):
    url = "https://www.digikey.com/en/products/result?" + urllib.parse.urlencode({"keywords": query})
    text, fetched, final = fetcher.get(url, headers={"Accept": "text/html"})
    rows, problem = parse_digikey_listing(text, fetched)
    if problem:
        raise FetchError(f"digikey: {problem}")
    out = []
    for r in rows:
        if not matches(r.mpn, patterns):
            continue
        if r.url and r.url.startswith("https://www.digikey.com/en/products/detail/"):
            try:
                dtext, dfetched, _ = fetcher.get(r.url, headers={"Accept": "text/html"})
                d = parse_digikey_detail(dtext, dfetched)
                if d:
                    d.url = r.url
                    if d.stock is None:
                        d.stock = r.stock
                    r = d
            except FetchError as e:
                r.note = f"detail page not read ({e}); listing tiers only"
        elif not r.url:
            r.url = final
        out.append(r)
    return out
