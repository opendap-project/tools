"""The placement and mechanical checks of the PCB craft check: the placement grid and orientation (CRAFT-30 to
CRAFT-33), mirrored blocks (CRAFT-34) and mounting holes (CRAFT-36). pcb-craft-check.py binds its limits (bind) and
gives it KiCad's module once a board is checked (use). Python 3.9 (KiCad's)."""
import pcbmodel  # noqa: F401
from pcbmodel import Check, _groups, norm_deg, prefix, to_mm

pcbnew = None  # KiCad's module, set by use()
GRID = MOUNTING = PASSIVES = None  # the check script's limits, set by bind()


def bind(names):
    """Take the check script's upper-case constants (its limits and sets)."""
    globals().update({k: v for k, v in names.items() if k.isupper()})


def use(module):
    """Take KiCad's pcbnew module once the check script has loaded it."""
    global pcbnew
    pcbnew = module


def check_placement(b, out):
    c30 = Check("CRAFT-30", "Q2", f"Footprints on the {GRID} mm placement grid")
    c31 = Check("CRAFT-31", "Q2", "Footprint rotations in multiples of 90 degrees")
    c32 = Check("CRAFT-32", "Q3", "Passives in a group share one orientation")
    c33 = Check("CRAFT-33", "Q3", "Passives in a group aligned in rows or columns")
    origin = b.board.GetDesignSettings().GetGridOrigin()
    step = pcbnew.FromMM(GRID)
    for fp in b.fps:
        pos = fp.GetPosition()
        if not b.is_exempt(fp, c30.id, c30):
            if (pos.x - origin.x) % step or (pos.y - origin.y) % step:
                c30.fail(f"{fp.GetReference()} at ({to_mm(pos.x):.4f}, {to_mm(pos.y):.4f}) mm")
        if not b.is_exempt(fp, c31.id, c31):
            rot = norm_deg(fp.GetOrientationDegrees())
            if abs(rot / 90.0 - round(rot / 90.0)) > 1e-6:
                c31.fail(f"{fp.GetReference()} at {rot:g} degrees")
    for key, fps in sorted(_groups(b).items()):
        passives = [fp for fp in fps if prefix(fp) in PASSIVES and len(list(fp.Pads())) == 2]
        if len(passives) < 2:
            continue
        orient = {}
        for fp in passives:
            if b.is_exempt(fp, c32.id, c32):
                continue
            orient.setdefault(round(norm_deg(fp.GetOrientationDegrees())) % 180, []).append(fp.GetReference())
        if len(orient) > 1:
            c32.fail(f"{key}: " + "; ".join(f"{a} deg: {', '.join(sorted(r))}" for a, r in sorted(orient.items())))
        pos = {fp.GetReference(): (fp.GetPosition().x, fp.GetPosition().y) for fp in passives}
        tol = pcbnew.FromMM(0.01)
        for fp in passives:
            if b.is_exempt(fp, c33.id, c33):
                continue
            x, y = pos[fp.GetReference()]
            if not any(r != fp.GetReference() and (abs(px - x) <= tol or abs(py - y) <= tol)
                       for r, (px, py) in pos.items()):
                c33.fail(f"{key}: {fp.GetReference()} shares no row or column with another passive")
    out += [c30, c31, c32, c33]


def check_symmetry(b, cfg, out):
    c = Check("CRAFT-34", "Q2", "Mirrored channels laid out symmetrically")
    pairs_cfg = cfg.get("symmetry", [])
    if not pairs_cfg:
        c.applicable = False
        c.info.append("no [[symmetry]] in the configuration")
        out.append(c)
        return
    by_ref = {fp.GetReference(): fp for fp in b.fps}
    for sym in pairs_cfg:
        pcbmodel.symmetry(b, sym, by_ref, c)
    out.append(c)


def check_mounting(b, out):
    c = Check("CRAFT-36", "Q3", "One mounting-hole (screw) size per board")
    holes = {}
    for fp in b.fps:
        if prefix(fp) in MOUNTING and not b.is_exempt(fp, c.id, c):
            holes.setdefault(str(fp.GetFPID().GetLibItemName()), []).append(fp.GetReference())
    if len(holes) > 1:
        c.fail("; ".join(f"{k}: {', '.join(sorted(v))}" for k, v in sorted(holes.items())))
    out.append(c)
