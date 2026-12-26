"""Tables, notes and the drawing-sheet frame: the rail and interface tables at the lower left, the Notes
box above the title block (CRAFT-170, -172)."""

from __future__ import annotations

from .grid import G, snap, snap_down


def rail_table(sheet, x, y, rows, w=(30.48, 50.8, 99.06)):
    return sheet.table(x, y, list(w), [["Rail", "Capacitors", "Requirement and source"]] + rows, "rails",
                       title="Rails")


def iface_table(sheet, x, y, rows, w=(38.1, 22.86, 119.38)):
    return sheet.table(x, y, list(w), [["Net", "Direction", "Absent state (block not fitted)"]] + rows, "iface",
                       title="Interface")


def notes(sheet, lines, x, y, w):
    text = "Notes\n" + "\n".join(lines)
    return sheet.text_box(text, x, y, w)


TB = (130.0, 32.0)   # title block of the OpenDAP drawing sheet
MARGIN = 14.0        # page margin 10 mm plus the 4 mm zone band of the frame


def frame(sheet):
    return (420.0, 297.0) if sheet.paper == "A3" else (297.0, 210.0)


def tb_box(sheet):
    """The title block's (x0, y0, x1, y1) on the page."""
    W, H = frame(sheet)
    return W - MARGIN - TB[0], H - MARGIN - TB[1], W - MARGIN, H - MARGIN


def corner_notes(sheet, lines, w=None, y=None, right=None):
    """The Notes text box, right-aligned above the title block (template layout); a sheet whose
    bottom row needs that corner passes the top y of a free band instead."""
    x0, y0, x1, _ = tb_box(sheet)
    text = "Notes\n" + "\n".join(lines)
    h = G * -(-(len(text.split("\n")) * 2.03 + 3.81) // G)    # stroke text pitch 1.6 x 1.27 mm
    w = w or (x1 - x0)
    x = snap_down((x1 if right is None else right) - w)    # never past the right edge
    y = snap(y0 - h - 2.54) if y is None else snap(y)
    sheet.text_box(text, x, y, snap(w), h)
    sheet.notes_top = y
    return y


def finalize_tables(sheet):
    """Interface and rail tables at the lower left, left of the title block (CRAFT-170, -172).
    On A3 they sit side by side, bottom-aligned; on A4 the rail table under the interface table."""
    from .sheet import row_height
    W, H = frame(sheet)
    x = 22.86
    tx0 = tb_box(sheet)[0]
    width = snap(tx0 - x - 7.62)
    bottom = H - MARGIN - 2.54
    rails = getattr(sheet, "rail_rows", None)
    iface = getattr(sheet, "iface_rows", None)
    rh = ["Rail", "Capacitors", "Requirement and source"]
    ih = ["Net", "Direction", "Absent state (block not fitted)"]
    at = getattr(sheet, "tables_at", None)       # (x, y_top, width): a sheet that keeps its tables elsewhere
    if at:
        tx, ty, tw = at
        if rails:
            rw = [27.94, snap(tw * 0.3), tw - 27.94 - snap(tw * 0.3)]
            ty = ty + 5.08 + sheet.table(tx, ty + 5.08, rw, [rh] + rails, "rails", title="Rails") + 7.62
        if iface:
            iw = [38.1, 22.86, tw - 60.96]
            sheet.table(tx, ty + 5.08, iw, [ih] + iface, "iface", title="Interface")
        sheet.tables_top = H - MARGIN
        return
    if sheet.paper == "A3" and rails and iface:
        wi = snap(width * 0.48)
        wr = snap(width - wi - 7.62)
        iw = [38.1, 22.86, wi - 60.96]
        rw = [27.94, snap(wr * 0.3), wr - 27.94 - snap(wr * 0.3)]
        hi = sum(row_height(r, iw) for r in [ih] + iface)
        hr = sum(row_height(r, rw) for r in [rh] + rails)
        top = snap(bottom - max(hi, hr))
        sheet.table(x, top, iw, [ih] + iface, "iface", title="Interface")
        sheet.table(x + wi + 7.62, top, rw, [rh] + rails, "rails", title="Rails")
        sheet.tables_top = top - 5.08
        return
    y = bottom
    if rails:
        rw = [27.94, snap(width * 0.32), width - 27.94 - snap(width * 0.32)]
        y = snap(y - sum(row_height(r, rw) for r in [rh] + rails))
        sheet.table(x, y, rw, [rh] + rails, "rails", title="Rails")
        y -= 7.62
    if iface:
        iw = [45.72, 25.4, width - 71.12]
        y = snap(y - sum(row_height(r, iw) for r in [ih] + iface))
        sheet.table(x, y, iw, [ih] + iface, "iface", title="Interface")
    sheet.tables_top = y - 5.08
