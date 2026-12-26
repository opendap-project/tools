"""The copper checks of the PCB craft check: tracks, vias and drills (CRAFT-42 to CRAFT-48, CRAFT-51) and zones
(CRAFT-49, CRAFT-50). pcb-craft-check.py binds its limits (bind) and gives it KiCad's module once a board is checked
(use). Python 3.9 (KiCad's)."""
import fnmatch

from pcbmodel import Check, angle_ok, to_mm

pcbnew = None  # KiCad's module, set by use()
GRID = IMPEDANCE = MAX_DRILLS = ZONE_MIN_WIDTH = None  # the check script's limits, set by bind()


def bind(names):
    """Take the check script's upper-case constants (its limits and sets)."""
    globals().update({k: v for k, v in names.items() if k.isupper()})


def use(module):
    """Take KiCad's pcbnew module once the check script has loaded it."""
    global pcbnew
    pcbnew = module


def check_copper(b, out):
    c42 = Check("CRAFT-42", "Q3", "Arcs only on impedance-controlled net classes")
    c44 = Check("CRAFT-44", "Q3", "At most two track widths per net class")
    c46 = Check("CRAFT-46", "Q3", f"At most {MAX_DRILLS} mechanical drill sizes")
    c48 = Check("CRAFT-48", "Q3", "One teardrop policy for the board")
    c51 = Check("CRAFT-51", "Q3", "Stitching vias of one size, on the placement grid")
    widths, drills, vias, ends = {}, set(), {}, set()
    tracks = list(b.board.GetTracks())
    for t in tracks:
        cls = t.GetClass()
        if cls in ("PCB_TRACK", "PCB_ARC"):
            ends.add((t.GetNetCode(), t.GetStart().x, t.GetStart().y))
            ends.add((t.GetNetCode(), t.GetEnd().x, t.GetEnd().y))
        nc = t.GetNetClassName()
        if cls == "PCB_ARC" and not any(fnmatch.fnmatchcase(nc, p) for p in IMPEDANCE):
            c42.fail(f"arc on net {t.GetNetname() or '(no net)'} (class {nc})")
        if cls == "PCB_TRACK":
            widths.setdefault(nc, set()).add(round(to_mm(t.GetWidth()), 4))
    teardrops = {}
    for t in tracks:
        if t.GetClass() != "PCB_VIA":
            continue
        key = (round(to_mm(t.GetDrillValue()), 4), round(to_mm(t.GetWidth(pcbnew.F_Cu)), 4))
        micro = t.GetViaType() == pcbnew.VIATYPE_MICROVIA
        vias.setdefault(("micro " if micro else "") + f"{key[0]}/{key[1]}", 0)
        vias[("micro " if micro else "") + f"{key[0]}/{key[1]}"] += 1
        if not micro:
            drills.add(key[0])
        connected = (t.GetNetCode(), t.GetPosition().x, t.GetPosition().y) in ends
        if connected:
            teardrops.setdefault(bool(t.GetTeardropsEnabled()), []).append("via")
    for nc, ws in sorted(widths.items()):
        if len(ws) > 2:
            c44.fail(f"class {nc}: {len(ws)} widths ({', '.join(str(w) for w in sorted(ws))} mm)")
    for fp in b.fps:
        for p in fp.Pads():
            if p.HasHole() if hasattr(p, "HasHole") else p.GetAttribute() in (pcbnew.PAD_ATTRIB_PTH, pcbnew.PAD_ATTRIB_NPTH):
                ds = p.GetDrillSize()
                if ds.x > 0:
                    drills.add(round(to_mm(min(ds.x, ds.y)), 4) if ds.x == ds.y
                               else f"slot {round(to_mm(ds.x), 4)}x{round(to_mm(ds.y), 4)}")
            if (p.GetNetCode(), p.GetPosition().x, p.GetPosition().y) in ends:
                teardrops.setdefault(bool(p.GetTeardropsEnabled()), []).append("pad")
    if len(drills) > MAX_DRILLS:
        c46.fail(f"{len(drills)} drill sizes")
    c46.info.append("drills (mm): " + ", ".join(str(d) for d in sorted(drills, key=str)))
    c46.info.append("vias (drill/land mm: count): " + ", ".join(f"{k}: {v}" for k, v in sorted(vias.items())))
    if len(teardrops) > 1:
        c48.fail(f"teardrops on {len(teardrops[True])} and off on {len(teardrops[False])} track junctions")
    stitch = {}
    step = pcbnew.FromMM(GRID)
    origin = b.board.GetDesignSettings().GetGridOrigin()
    for t in tracks:
        if t.GetClass() != "PCB_VIA":
            continue
        if (t.GetNetCode(), t.GetPosition().x, t.GetPosition().y) in ends:
            continue
        key = f"{round(to_mm(t.GetDrillValue()), 4)}/{round(to_mm(t.GetWidth(pcbnew.F_Cu)), 4)}"
        stitch.setdefault(key, 0)
        stitch[key] += 1
        p = t.GetPosition()
        if (p.x - origin.x) % step or (p.y - origin.y) % step:
            c51.fail(f"stitching via at ({to_mm(p.x):.4f}, {to_mm(p.y):.4f}) mm is off the grid")
    if len(stitch) > 1:
        c51.fail("stitching vias in several sizes: " + ", ".join(f"{k} ({v})" for k, v in sorted(stitch.items())))
    out += [c42, c44, c46, c48, c51]


def check_zones(b, out):
    c49 = Check("CRAFT-49", "Q2", "Copper zones remove islands")
    c50 = Check("CRAFT-50", "Q3", f"Copper zones: minimum width {ZONE_MIN_WIDTH} mm, outlines at 45-degree multiples")
    for z in b.board.Zones():
        if z.GetIsRuleArea():
            continue
        name = z.GetZoneName() or z.GetNetname() or "zone"
        if z.GetIslandRemovalMode() == pcbnew.ISLAND_REMOVAL_MODE_NEVER:
            c49.fail(f"{name}: island removal is off")
        if to_mm(z.GetMinThickness()) < ZONE_MIN_WIDTH - 1e-9:
            c50.fail(f"{name}: minimum width {to_mm(z.GetMinThickness()):g} mm")
        ol = z.Outline()
        for k in range(ol.OutlineCount()):
            o = ol.Outline(k)
            n = o.PointCount()
            for i in range(n):
                a, e = o.CPoint(i), o.CPoint((i + 1) % n)
                if not angle_ok(to_mm(e.x - a.x), to_mm(e.y - a.y)):
                    c50.fail(f"{name}: outline edge at ({to_mm(a.x):.3f}, {to_mm(a.y):.3f}) is not at a 45-degree multiple")
                    break
    out += [c49, c50]
