#!/usr/bin/env python3
"""The consignment list of a fab package: the BOM lines a board supplies to the assembler itself, with how many to
send.

Inputs: the package's BOM (<name>-bom.csv, kicad-cli's grouped BOM), the board's consignment file
(opendap.consignment/v1: [[line]] mpn, reason) and an assembly house file (opendap.assembly-house/v1) whose
[consignment] table publishes the attrition: [[consignment.attrition]] rules, first match wins, each with
`patterns` (regular expressions on the footprint name: the BOM's Package without its library), `minimum` (pieces,
optional), `extra` (pieces over the need) and `cite`. To supply = max(minimum, per board x boards + extra).

The list names parts, designators and quantities only, the columns below. Standard library only.
Exit status: 0 written, 1 a consigned MPN is not in the BOM or no rule matches, 2 usage error.
"""
import argparse
import csv
import re
import sys
import tomllib

SCHEMA = "opendap.consignment/v1"
HOUSE = "opendap.assembly-house/v1"
COLUMNS = ["Manufacturer Part Number", "Manufacturer", "Package", "Designator", "Per board", "Boards", "Needed",
           "Attrition rule", "To supply", "Reason"]


def _toml(path, schema):
    with open(path, "rb") as fh:
        data = tomllib.load(fh)
    if data.get("schema") != schema:
        raise ValueError(f"{path}: schema is not {schema}")
    return data


def bom(path):
    """kicad-cli's grouped BOM: {mpn: {refs, qty, package, manufacturer}}."""
    out = {}
    with open(path, encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            mpn = (r.get("Manufacturer Part Number") or "").strip()
            if not mpn:
                continue
            e = out.setdefault(mpn, {"refs": [], "qty": 0, "package": r.get("Package", ""),
                                     "manufacturer": r.get("Manufacturer", "")})
            e["refs"] += [x for x in r.get("Designator", "").split(",") if x]
            e["qty"] += int(r.get("Quantity") or 0)
    return out


def rule_for(package, rules):
    name = package.rsplit(":", 1)[-1]  # the footprint name, without its library
    for r in rules:
        if any(re.search(p, name) for p in r["patterns"]):
            return r
    return None


def rows(bom_path, list_path, house_path, boards):
    lines = _toml(list_path, SCHEMA).get("line", [])
    rules = (_toml(house_path, HOUSE).get("consignment") or {}).get("attrition") or []
    parts = bom(bom_path)
    out = []
    for ln in lines:
        mpn = ln["mpn"]
        if mpn not in parts:
            raise ValueError(f"consigned {mpn} is not in the BOM {bom_path}")
        p = parts[mpn]
        rule = rule_for(p["package"], rules)
        if rule is None:
            raise ValueError(f"no attrition rule of {house_path} matches {mpn} ({p['package']})")
        need = p["qty"] * boards
        out.append({"mpn": mpn, "manufacturer": p["manufacturer"], "package": p["package"],
                    "refs": ",".join(p["refs"]), "per_board": p["qty"], "boards": boards, "need": need,
                    "rule": rule["cite"], "supply": max(rule.get("minimum", 0), need + rule["extra"]),
                    "reason": ln.get("reason", "")})
    return out


def write(path, rs, house_path):
    packaging = (_toml(house_path, HOUSE).get("consignment") or {})
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(COLUMNS)
        for r in rs:
            w.writerow([r["mpn"], r["manufacturer"], r["package"], r["refs"], r["per_board"], r["boards"], r["need"],
                        r["rule"], r["supply"], r["reason"]])
        if packaging.get("packaging"):
            w.writerow([])
            w.writerow([f"Packaging: {packaging['packaging']} ({packaging.get('packaging_cite', '')})"])


def main(argv=None):
    ap = argparse.ArgumentParser(prog="consign.py", description=__doc__.split("\n")[0])
    ap.add_argument("bom")
    ap.add_argument("consignment")
    ap.add_argument("house")
    ap.add_argument("--boards", type=int, required=True, help="assembled boards in the order")
    ap.add_argument("--out", required=True, help="the <name>-consignment.csv to write")
    a = ap.parse_args(argv)
    if a.boards < 1:
        ap.error("--boards must be at least 1")
    try:
        rs = rows(a.bom, a.consignment, a.house, a.boards)
    except (ValueError, OSError, KeyError) as e:
        sys.stderr.write(f"consign: {e}\n")
        return 1
    write(a.out, rs, a.house)
    return 0


if __name__ == "__main__":
    sys.exit(main())
