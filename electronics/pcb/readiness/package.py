"""The PCBA package against the board: the pick-and-place and BOM files `odw pcb fab` writes (<name>-pos.csv,
<name>-bom.csv), line by line.

kicad-cli pcb export pos (KiCad 10, CSV, mm, no --use-drill-file-origin) writes each footprint's anchor with
PosX = x and PosY = -y of the board file, Rot = the footprint's rotation as the board file stores it (both sides) and
Side top or bottom; the BOM groups by Value, Footprint and MPN with the Designator column a comma-separated list.
"""
import csv
import glob
import os

TOL = 0.0005  # mm: the CSV's six decimals against the board file's own


def _one(folder, suffix):
    found = sorted(glob.glob(os.path.join(folder, "*" + suffix)))
    return found[0] if found else None


class Package:
    def __init__(self, folder):
        self.folder = folder
        self.pos_file, self.bom_file = _one(folder, "-pos.csv"), _one(folder, "-bom.csv")
        self.pos, self.bom = {}, {}
        if self.pos_file:
            with open(self.pos_file, encoding="utf-8", newline="") as fh:
                for r in csv.DictReader(fh):
                    self.pos[r["Ref"]] = r
        if self.bom_file:
            with open(self.bom_file, encoding="utf-8", newline="") as fh:
                for r in csv.DictReader(fh):
                    for ref in (x.strip() for x in r.get("Designator", "").split(",")):
                        if ref:
                            self.bom[ref] = r

    def cpl(self, line):
        if not self.pos_file:
            return "fail", f"no *-pos.csv in {self.folder}"
        placed = [p for p in line["parts"] if not {"exclude_from_pos_files", "dnp"} & p["attrs"]]
        if not placed:
            return "n/a", "no part of the line is in the pick-and-place (exclude_from_pos_files)"
        bad = []
        for p in placed:
            r = self.pos.get(p["ref"])
            if r is None:
                bad.append(f"{p['ref']} missing")
                continue
            side = "bottom" if p["side"] == "B" else "top"
            turn = (float(r["Rot"]) - p["rot"]) % 360
            if (abs(float(r["PosX"]) - p["x"]) > TOL or abs(float(r["PosY"]) + p["y"]) > TOL
                    or min(turn, 360 - turn) > TOL or r["Side"] != side):
                bad.append(f"{p['ref']} at ({r['PosX']}, {r['PosY']}, {r['Rot']}, {r['Side']}), board ({p['x']}, {-p['y']}, {p['rot']}, {side})")
        if bad:
            return "fail", "; ".join(bad[:3]) + (f" and {len(bad) - 3} more" if len(bad) > 3 else "")
        return "pass", f"{len(placed)} placement{'s' if len(placed) > 1 else ''} as the board"

    def bom_row(self, line):
        if not self.bom_file:
            return "fail", f"no *-bom.csv in {self.folder}"
        refs = {p["ref"] for p in line["parts"]}
        rows = {id(self.bom[r]): self.bom[r] for r in refs if r in self.bom}
        missing = sorted(refs - set(self.bom))
        if missing:
            return "fail", f"not in the BOM: {', '.join(missing[:5])}"
        if len(rows) != 1:
            return "fail", f"split over {len(rows)} BOM rows"
        row = next(iter(rows.values()))
        listed = {x.strip() for x in row["Designator"].split(",") if x.strip()}
        if listed != refs:
            return "fail", f"the BOM row also lists {', '.join(sorted(listed - refs)[:5])}"
        if row.get("Manufacturer Part Number", "") != line["mpn"]:
            return "fail", f"BOM MPN {row.get('Manufacturer Part Number')!r}, board {line['mpn']!r}"
        return "pass", f"one row, {row.get('Quantity', len(refs))} × {line['mpn'] or row.get('Value')}"

    def extra(self, board_refs_pos, board_refs_bom):
        """References in the package that the board does not place or list."""
        return sorted(set(self.pos) - board_refs_pos), sorted(set(self.bom) - board_refs_bom)
