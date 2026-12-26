"""The net rules of the schematic craft check (sch-craft-check.py): net and label names (CRAFT-84), rails and power
symbols (CRAFT-85), global labels (CRAFT-150), hierarchical labels by side (CRAFT-114) and net classes (CRAFT-155).
bind(names) gives it the check script's constants. Python 3.9."""
import os
import re

from sexpr import kids, load_toml, prop_text, val, xy

# Bound from the check script (bind):
BUS_ALIAS = BUS_GROUP = GROUND = NET_SIGNAL = None


def bind(names):
    """Take the check script's upper-case constants (its limits and sets, read from tools/craft/rules.toml)."""
    globals().update({k: v for k, v in names.items() if k.isupper()})


# CRAFT-84: functions that are commonly active low, so that an N prefix (NRESET, SPI_NCS) or an N/B
# suffix (RSTN, PMIC_RESETB) on them is read as an active-low marker. A bare N prefix is not: NFC_IRQ,
# NFC_VEN start with N, and _B ends LPDDR channel-B names (DDR_CA0_B).
ACTIVE_LOW_FUNC = ("RST|RESET|PRST|POR|CS|SS|CE|OE|WE|WR|RD|IRQ|INT|EN|PD|PWDN|SHDN|WP|HOLD|ALERT|"
                   "FAULT|FLT|PG|PGOOD|BUSY|RDY|READY|STBY|WAKE|BOOT")
ACTIVE_LOW_TOKEN = re.compile(rf"^(N({ACTIVE_LOW_FUNC})\d*|({ACTIVE_LOW_FUNC})\d*[NB]|BAR)$")


def rail_like(name, rails=()):
    """CRAFT-113: a sheet pin that carries a supply. A declared rail, or a name shaped like one
    (VBUS, VSYS_LV, P5V1_SRC); an active-low signal (_N, CRAFT-84) never is one, whatever its
    first letter (VOLDN_N, the T1's Vol- button, was read as a rail on 2026-10-26)."""
    if name in rails:
        return True
    if name.upper().endswith("_N"):
        return False
    return bool(re.match(r"^(V[A-Z0-9_]*|.*\d+V\d*.*)$", name, re.I))


def active_low_problem(name):
    """Why a net name marks active low other than with the suffix _N (CRAFT-84), or None."""
    if "~{" in name:
        return "uses an overbar; active-low nets end in _N"
    if re.search(r"[#!]", name):
        return "uses '#' or '!'; active low is the suffix _N"
    if re.match(r"^n[A-Z]", name):
        return "uses an 'n' prefix; active low is the suffix _N"
    base = re.sub(r"(\[\d+\.\.\d+\]|\{.*\})$", "", name)
    for token in base.split("_"):
        if ACTIVE_LOW_TOKEN.match(token):
            return f"marks active low in {token!r}; active low is the suffix _N"
    return None


def net_name_problem(name, aliases=None):
    """Why a label name breaks CRAFT-84, or None. A bus is a vector (D[0..7]), a prefixed group
    (I2C2{SCL SDA}) or an unprefixed group naming one of the project's bus aliases ({DDR_CHA},
    whose members keep their own names); the alias must exist in the project's
    schematic.bus_aliases."""
    m = BUS_ALIAS.match(name)
    if m:
        if m.group(1) not in (aliases or {}):
            return f"names bus alias {m.group(1)!r}, which the project does not define"
        return None
    low = active_low_problem(name)
    if low:
        return low
    if not NET_SIGNAL.match(name) and not BUS_GROUP.match(name):
        return "is not UPPER_SNAKE_CASE"
    return None
# CRAFT-141: number, one space, SI prefix, unit ("4.7 kΩ", "100 nF", "24.576 MHz"); µ is U+00B5, Ω U+03A9.


def check_power_symbol(sym, ref, where, rails, c):
    """A power symbol names a rail of the power tree; a ground symbol points down (CRAFT-85)."""
    net = prop_text(sym, "Value", "")
    if net not in rails:
        c["CRAFT-85"].fail(f"{where}: power symbol {net!r} is not a rail of the power tree")
    ang = round(xy(sym)[2]) % 360
    if GROUND.match(net) and ang != 0:
        c["CRAFT-85"].fail(f"{where}: ground symbol {ref} rotated {ang}° (points down at 0°)")


def check_labels(s, where, rails, aliases, c):
    """Global labels only for rails (CRAFT-150), label names (CRAFT-84) and, on a block sheet, hierarchical labels on
    the side of their direction (CRAFT-114)."""
    n = s.node
    for gl in kids(n, "global_label"):
        if gl[1] not in rails:
            c["CRAFT-150"].fail(f"{where}: global label {gl[1]!r} is not a rail")
    for lab in kids(n, "label") + kids(n, "global_label") + kids(n, "hierarchical_label"):
        name = lab[1]
        base = re.sub(r"\{.*\}$", "", name)
        if base in rails:
            continue
        problem = net_name_problem(name, aliases)
        if problem:
            c["CRAFT-84"].fail(f"{where}: net {name!r} {problem}")
    if s.is_block:
        xs = [xy(o)[0] for o in s.symbols()] or [0]
        mid = (min(xs) + max(xs)) / 2
        for hl in kids(n, "hierarchical_label"):
            shape = val(hl, "shape")
            x = xy(hl)[0]
            if shape == "input" and x > mid and hl[1] not in rails:
                c["CRAFT-114"].fail(f"{where}: input {hl[1]} on the right half")
            if shape == "output" and x < mid and hl[1] not in rails:
                c["CRAFT-114"].fail(f"{where}: output {hl[1]} on the left half")


def check_configured(design, cfg, cfg_dir, power_found, c):
    """The rails and net classes the configuration names: power symbols in the configured rails (CRAFT-85), net
    classes equal between the project and netclasses.toml (CRAFT-155)."""
    if cfg.get("rails"):
        unknown = power_found - set(cfg["rails"]) - {"GND"}
        for r in sorted(unknown):
            c["CRAFT-85"].fail(f"power symbol {r!r} is not in the configured rails")
    nc = cfg.get("netclasses")
    if nc:
        toml_classes = {k["name"] for k in load_toml(os.path.join(cfg_dir, nc)).get("class", [])}
        ns = design.pro.get("net_settings", {})
        pro_classes = {k["name"] for k in ns.get("classes", [])} - {"Default"}
        used = {p.get("netclass") for p in ns.get("netclass_patterns", []) or []}
        for s in design.sheets:
            for d in kids(s.node, "directive_label") + kids(s.node, "netclass_flag"):
                v = prop_text(d, "Netclass")
                if v:
                    used.add(v)
        for k in sorted(toml_classes - pro_classes):
            c["CRAFT-155"].fail(f"class {k} of netclasses.toml missing from the project")
        for k in sorted((pro_classes | used) - toml_classes - {None}):
            c["CRAFT-155"].fail(f"class {k} is not in netclasses.toml")
    else:
        c["CRAFT-155"].applicable = False
        c["CRAFT-155"].info.append("no netclasses file configured")
