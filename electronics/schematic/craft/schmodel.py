"""The model of the schematic craft check (tools/sch-craft-check.py): a check's result (Check, Checks) and the
schematic as the checks read it (Sheet, Design, rails, block interfaces). The rules live in their families
(symbols.py, nets.py, fields.py; the design checks in schdesign.py); their names stay importable from here.
Python 3.9."""
import json
import os

from sexpr import flag, kid, kids, load_toml, parse, prop_text, val

# The rules' names, as the check script and schreport.py import them from here.
from fields import CONSTRAINT, UNIT_VALUE, URL, VALUE_UNIT, value_problem  # noqa: E402,F401
from nets import ACTIVE_LOW_FUNC, ACTIVE_LOW_TOKEN, active_low_problem, net_name_problem, rail_like  # noqa: E402,F401
from symbols import (check_symbol, lib_body_rects, lib_pins, lib_units, pin_name, pin_side,  # noqa: E402,F401
                     ref_prefix)


def bind(names):
    """Take the check script's upper-case constants (none read here since the rules moved; kept for the script's
    one binding loop)."""
    globals().update({k: v for k, v in names.items() if k.isupper()})


# ---------------------------------------------------------------- results

class Check:
    def __init__(self, cid, level, title, enforcement="CHK"):
        self.id, self.level, self.title, self.enforcement = cid, level, title, enforcement
        self.findings, self.info, self.applicable = [], [], True

    def fail(self, msg):
        self.findings.append(msg)

    @property
    def status(self):
        if not self.applicable:
            return "n/a"
        return "fail" if self.findings else "pass"

    def as_dict(self):
        return {"id": self.id, "level": self.level, "title": self.title,
                "enforcement": self.enforcement, "status": self.status,
                "findings": self.findings, "exempt": [], "info": self.info}


class Checks(dict):
    def add(self, cid, level, title, enforcement="CHK"):
        self[cid] = Check(cid, level, title, enforcement)
        return self[cid]


# ---------------------------------------------------------------- symbols (libraries and embedded)





# ---------------------------------------------------------------- the schematic

class Sheet:
    def __init__(self, path, node, inst_path, page, block_field=None, sheet_node=None):
        self.path, self.node, self.inst_path, self.page = path, node, inst_path, page
        self.block_field, self.sheet_node = block_field, sheet_node
        self.name = os.path.basename(path)
        tb = kid(node, "title_block")
        self.tb = {}
        if tb is not None:
            for k in tb[1:]:
                if k[0] == "comment":
                    self.tb[f"comment{k[1]}"] = k[2]
                else:
                    self.tb[k[0]] = k[1] if len(k) > 1 else ""
        self.role = self.tb.get("comment1", "")
        self.lib = {s[1]: s for s in kids(kid(node, "lib_symbols") or ["lib_symbols"], "symbol")}

    @property
    def is_block(self):
        return self.role.startswith("blk.")

    def symbols(self):
        return kids(self.node, "symbol")

    def reference(self, sym):
        for proj in kids(kid(sym, "instances") or ["instances"], "project"):
            for p in kids(proj, "path"):
                if p[1] == self.inst_path:
                    return val(p, "reference", prop_text(sym, "Reference"))
        return prop_text(sym, "Reference", "?")


class Design:
    def __init__(self, root):
        self.root = os.path.abspath(root)
        self.dir = os.path.dirname(self.root)
        self.sheets = []
        self.sheet_symbols = []  # (parent Sheet, sheet node, child Sheet)
        node = self.load(self.root)
        page = "1"
        for inst in kids(kid(node, "sheet_instances") or ["x"], "path"):
            if inst[1] == "/":
                page = val(inst, "page", "1")
        self.walk(self.root, node, "/" + val(node, "uuid", ""), page, None, None, set())
        pro = os.path.splitext(self.root)[0] + ".kicad_pro"
        self.pro_path = pro if os.path.exists(pro) else None
        self.pro = {}
        if self.pro_path:
            with open(pro, encoding="utf-8") as fh:
                self.pro = json.load(fh)

    @staticmethod
    def load(path):
        with open(path, encoding="utf-8") as fh:
            return parse(fh.read())

    def walk(self, path, node, inst_path, page, block_field, sheet_node, seen):
        sheet = Sheet(path, node, inst_path, page, block_field, sheet_node)
        self.sheets.append(sheet)
        if path in seen:
            return
        for sn in kids(node, "sheet"):
            fname = prop_text(sn, "Sheetfile") or prop_text(sn, "Sheet file")
            child_path = os.path.join(os.path.dirname(path), fname)
            uuid = val(sn, "uuid", "")
            child_inst = inst_path.rstrip("/") + "/" + uuid if inst_path != "/" else "/" + uuid
            cpage = None
            for proj in kids(kid(sn, "instances") or ["x"], "project"):
                for p in kids(proj, "path"):
                    cpage = val(p, "page", cpage)
            if not os.path.exists(child_path):
                continue
            child_node = self.load(child_path)
            before = len(self.sheets)
            self.walk(child_path, child_node, child_inst, cpage or "?", prop_text(sn, "Block"), sn,
                      seen | {path})
            self.sheet_symbols.append((sheet, sn, self.sheets[before]))


def project_vars(design):
    return design.pro.get("text_variables", {}) or {}


def rails_of(design, cfg):
    rails = set(cfg.get("rails", []))
    found = set()
    for s in design.sheets:
        for sym in s.symbols():
            lib = s.lib.get(val(sym, "lib_id", ""))
            if lib is not None and flag(lib, "power") and not s.reference(sym).startswith("#FLG"):
                found.add(prop_text(sym, "Value", ""))
    return (rails or found), found


def interface_of(cfg, cfg_dir):
    blocks = {}
    src = cfg.get("blocks")
    if src:
        extra = load_toml(os.path.join(cfg_dir, src))
        for b in extra.get("block", []):
            blocks[b["id"]] = list(b.get("interface", []))
    for b in cfg.get("block", []):
        blocks[b["id"]] = list(b.get("interface", []))
    return blocks
