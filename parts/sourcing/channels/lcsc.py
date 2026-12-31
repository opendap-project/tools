"""LCSC, keyless: the JLCPCB parts API (selectSmtComponentList), which carries LCSC stock and prices."""
import json

from ..model import Listing, matches, parse_money, parse_qty


JLC_URL = "https://jlcpcb.com/api/overseas-pcb-order/v1/shoppingCart/smtGood/selectSmtComponentList"


def parse_jlc(text, fetched=""):
    try:
        d = json.loads(text)
        rows = d["data"]["componentPageInfo"]["list"] or []
    except (ValueError, KeyError, TypeError):
        return []
    out = []
    for x in rows:
        breaks = {}
        for t in x.get("componentPrices") or []:
            q, p = parse_qty(t.get("startNumber")), parse_money(t.get("productPrice"))
            if q and p is not None:
                breaks[q] = min(p, breaks.get(q, p))
        stock = parse_qty(x.get("stockCount"))
        out.append(Listing(
            channel="lcsc", seller="LCSC (JLCPCB parts)", authorized=None,
            mpn=x.get("componentModelEn", ""), manufacturer=x.get("componentBrandEn", ""),
            stock=stock, breaks=sorted(breaks.items()), url=x.get("lcscGoodsUrl", ""),
            sku=x.get("componentCode", ""), source="jlcpcb api", fetched=fetched,
            note="" if stock else "no stock: listed price not actionable"))
    return out


def lcsc(fetcher, query, patterns):
    payload = json.dumps({"keyword": query, "currentPage": 1, "pageSize": 100})
    text, fetched, _ = fetcher.get(JLC_URL, method="POST", data=payload,
                                   headers={"Content-Type": "application/json"})
    return [r for r in parse_jlc(text, fetched) if matches(r.mpn, patterns)]
