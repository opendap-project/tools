"""Floorplan area budget: courtyard needs per zone and height class against the zone areas. Python 3.9, no KiCad.

Classes: F (front, or anywhere low), B (back, under the pocket or in the bands), T (tall: bands only),
E (edge parts). Each item gives its courtyard as `area` (an estimate, mm²), `refs` (placed parts, their
courtyards measured on the board) or `group` (the parts a named group lists). Placement: tall and edge
parts in the band, B parts on the back, F parts on what the back has left, then on the front.
"""
from geometry import back_split, zone_area


class BudgetError(Exception):
    pass


def _item_area(item, courtyard, groups):
    if "area" in item:
        return item["area"], "estimate"
    refs = groups.get(item["group"], []) if "group" in item else item.get("refs", [])
    missing = [r for r in refs if r not in courtyard]
    if missing or not refs:
        raise BudgetError("item %r: no placed part %s" % (item["item"], ", ".join(missing) or "named"))
    return sum(courtyard[r] for r in refs), "libs kicad/ courtyard"


def _zone(cfg, zname, items, courtyard):
    b = cfg["budget"]
    rows, need = [], {"F": 0.0, "B": 0.0, "T": 0.0, "E": 0.0}
    for item in items:
        a, source = _item_area(item, courtyard, cfg.get("groups", {}))
        rows.append({"item": item["item"], "courtyard_mm2": round(a, 1), "class": item["class"], "source": source})
        need[item["class"]] += a
    pas = b["passives"] * b["passive_share"][zname]
    rows.append({"item": "passives and test pads (share, est.)", "courtyard_mm2": round(pas, 1),
                 "class": "F", "source": "estimate, share est."})
    need["F"] += pas
    board_need = {k: v * (b["factor_edge"] if k == "E" else b["factor"]) for k, v in need.items()}
    zone = cfg["zones"][zname]
    holes = [tuple(h[:2]) for h in cfg.get("holes", [])]
    front = zone_area(zone, "F", holes, cfg["hole_keepout"])
    back = zone_area(zone, "B", holes, cfg["hole_keepout"])
    pocket, band = back_split(zone, cfg["pocket"])
    band_need = board_need["T"] + board_need["E"]
    back_need = board_need["B"]
    f_back = min(board_need["F"], max(0.0, back - band_need - back_need))
    f_front = board_need["F"] - f_back
    return {
        "items": rows, "courtyard_mm2": {k: round(v, 1) for k, v in need.items()},
        "board_need_mm2": round(sum(board_need.values()), 1),
        "front_area_mm2": round(front, 1), "back_area_mm2": round(back, 1),
        "back_pocket_mm2": round(pocket, 1), "back_band_mm2": round(band, 1),
        "band_need_mm2": round(band_need, 1), "band_use_pct": round(100 * band_need / band, 1) if band else None,
        "back_need_mm2": round(band_need + back_need + f_back, 1),
        "front_need_mm2": round(f_front, 1),
        "back_use_pct": round(100 * (band_need + back_need + f_back) / back, 1) if back else None,
        "front_use_pct": round(100 * f_front / front, 1) if front else None,
    }


def area_budget(cfg, courtyard):
    """The budget document: per zone, then totals against both sides of the outline."""
    b = cfg["budget"]
    res = {"factor": b["factor"], "factor_edge": b["factor_edge"], "zones": {}}
    for zname, items in b["zones"].items():
        res["zones"][zname] = _zone(cfg, zname, items, courtyard)
    tot = sum(z["board_need_mm2"] for z in res["zones"].values())
    w, h = cfg["outline"]
    res["total_need_mm2"] = round(tot, 1)
    res["board_both_sides_mm2"] = round(2 * w * h, 1)
    res["total_use_pct"] = round(100 * tot / (2 * w * h), 1)
    return res
