"""Layout: rows of two-pin parts, titled groups and the left-to-right flow of groups on a block sheet
(CRAFT-170, -171, -174), and the placement of sheet symbols on a parent sheet in reading order (CRAFT-111)."""

from __future__ import annotations

from . import config
from .drawparts import cat, net_text, part_text, vpart
from .drawtables import MARGIN, corner_notes, frame, tb_box
from .grid import FILE_CHAR, G, snap, snap_up


def prow(sheet, x, y, specs, gap=2.54, dnp=False, extra=None):
    """A row of vertical two-pin parts at height y from x: specs are (key, top_net, bottom_net).
    Neighbours with the same top net share one wire and one symbol or label (CRAFT-171); the pitch
    follows each part's text and the next symbol's value. Returns the row's bbox."""
    runs = []
    specs = [(cat().compact(sp[0], sheet.block, sp[1], sp[2]),) + tuple(sp[1:]) for sp in specs]
    for spec in specs:
        if runs and spec[1] is not None and runs[-1][-1][1] == spec[1]:
            runs[-1].append(spec)
        else:
            runs.append([spec])
    yt = snap(y - 6.35)
    xs = snap(x)
    right = left = xs
    prev = None          # (x of the last part, its text width, x of its run's symbol, that text width)
    top_need = bot_need = 0.0
    xs_prev = lw = xs
    for run in runs:
        a = run[0][1]
        half = net_text(a) / 2 if a in config.rails() else 0.0
        if prev is not None:
            lx, lw, sx, sw = prev
            xs = snap_up(max(xs, lx + 1.27 + lw + 1.27 + half, sx + sw + 1.27 + half))
        else:
            left = xs - half
        first = xs
        for j, (key, _a, b_net) in enumerate(run):
            if j and b_net in config.rails() and b_net != "GND":     # a rail value below: room for its text
                xs = snap(max(xs, xs_prev + net_text(b_net) + 1.27))
            if (j or prev is not None) and cat().parts[key]["kind"] == "RT":   # the thermistor's -t° left of its body
                xs = snap(xs + 3.81)
                if not j:
                    first = xs
            t_, b_ = vpart(sheet, key, xs, y, **({"dnp": True} if dnp else {}), **({"extra": dict(extra)} if extra else {}))
            sheet.wire(t_, (xs, yt))
            if j:
                sheet.wire((xs_prev, yt), (xs, yt))
                sheet.junction(xs_prev, yt)
            if b_net == "GND":
                sheet.wire(b_, (b_[0], b_[1] + 2.54))
                sheet.power("GND", b_[0], b_[1] + 2.54)
            else:
                sheet.attach(b_net, b_[0], b_[1], "down")
            bot_need = max(bot_need, 2.54 + (6.35 if b_net in config.rails() else net_text(b_net)))
            if b_net in config.rails() and b_net != "GND":      # a rail value centred below the part
                left = min(left, xs - net_text(b_net) / 2)
            xs_prev, lw = xs, part_text(key)
            if b_net in config.rails() and b_net != "GND":
                lw = max(lw, net_text(b_net) / 2)
            right = max(right, xs + 1.27 + lw)
            if j < len(run) - 1:
                xs = snap_up(xs + max(lw + 1.27, 5.08) + gap)
        sheet.attach(a, first, yt, "up")
        top_need = max(top_need, 2.54 + (3.81 if a in config.rails() else net_text(a)))
        prev = (xs_prev, lw, first, half)
        right = max(right, first + half)
        xs = snap_up(xs + lw + 1.27 + gap)
    return (snap(left - 2.54), snap(y - 3.81 - top_need), snap(right + 1.27), snap(y + 3.81 + bot_need))


class Group:
    """A titled group box drawn around what is placed in it (CRAFT-174): add bboxes, then close."""

    def __init__(self, sheet, title, pad=2.54):
        self.sheet, self.title, self.pad, self.boxes = sheet, title, pad, []

    def add(self, bbox):
        self.boxes.append(bbox)
        return bbox

    def close(self, min_w=0.0):
        x0 = min(b[0] for b in self.boxes) - self.pad
        y0 = min(b[1] for b in self.boxes) - self.pad
        x1 = max(b[2] for b in self.boxes) + self.pad
        y1 = max(b[3] for b in self.boxes) + self.pad
        x1 = max(x1, x0 + min_w, x0 + len(self.title) * 2.3 + 2.54)
        if self.title:          # an untitled group only collects its parts' bbox for an outer group
            self.sheet.group_box(self.title, snap(x0), snap(y0), snap(x1 - x0), snap(y1 - y0))
        return snap(x0), snap(y0), snap(x1), snap(y1)


def hbox(x, y, key, a, b, stub=2.54):
    """bbox of a horizontal two-pin part centred at (x, y) with nets a (left) and b (right)."""
    p = cat().parts[key]
    bottom = 5.08 + (1.27 if p["kind"] == "C" else 0.0) + (2.54 if p.get("spec") else 0.0)
    return (snap(x - 3.81 - stub - net_text(a)), y - 7.62, snap(x + 3.81 + stub + net_text(b)), snap_up(y + bottom))


def row_need(specs):
    top = max(2.54 + (3.81 if a in config.rails() else net_text(a)) for _, a, _ in specs)
    return top


def under(sheet, bbox, specs, x=None, gap=2.54):
    """A passive row (prow) placed below bbox, left-aligned with it unless x is given."""
    y = snap(bbox[3] + gap + row_need(specs) + 3.81)
    return prow(sheet, (x if x is not None else bbox[0] + 2.54), y, specs)


class Flow:
    """Lays groups out left to right in rows (CRAFT-170 upper band): draw a group anywhere,
    then place(mark, bbox) moves everything drawn since mark to the next free slot."""

    def __init__(self, sheet, x0=22.86, y0=30.48, x_max=None, gap=5.08):
        W, _H = frame(sheet)
        self.sheet, self.x0, self.x, self.y = sheet, x0, x0, y0
        self.x_max = x_max or (W - MARGIN - 3.81)
        self.gap, self.row_h = gap, 0.0

    def place(self, mark, bbox, newline=False):
        x0, y0, x1, y1 = bbox[0], bbox[1] - 5.08, bbox[2], bbox[3]   # room for the group title
        w, h = x1 - x0, y1 - y0
        if (newline or self.x + w > self.x_max) and self.x > self.x0:
            self.x, self.y, self.row_h = self.x0, snap(self.y + self.row_h + self.gap), 0.0
        dx, dy = snap(self.x - x0), snap(self.y - y0)
        self.sheet.shift(mark, dx, dy)
        if config.get().layout_debug:
            print(f"layout: {self.sheet.name}: {w:.0f} x {h:.0f} at ({self.x:.0f}, {self.y:.0f})")
        self.x = snap(self.x + w + self.gap)
        self.x_right = max(getattr(self, "x_right", 0.0), x1 + dx)
        self.row_h = max(self.row_h, h)
        return (x0 + dx, y0 + dy, x1 + dx, y1 + dy)

    def bottom(self):
        return snap(self.y + self.row_h)




BAND = 25.4   # the page-order check reads the root in bands of this height, then left to right (CRAFT-111)
CLEAR = 5.08  # clearance of every symbol, label and file name from the frame and the title block


def reading_order(rows):
    """The root's blocks in the order the diagram reads (CRAFT-111): row by row; inside a row,
    stack level by stack level, left to right. Page numbers are given in this order before
    anything is drawn, and layout_rows() then places the symbols so the plot reads the same way."""
    out = []
    for _title, items in rows:
        cols = [it if isinstance(it, list) else [it] for it in items]
        for k in range(max(len(c) for c in cols)):
            out += [c[k] for c in cols if len(c) > k and c[k] is not None]
    return out


def _band(y):
    return round(y / BAND)


def layout_rows(sheet, rows, x0=25.4, y0=25.4, gap=5.08, hgap=5.08, head=3.81, width_step=7.62):
    """Place sheet symbols in titled rows, left to right in reading order (CRAFT-111). A row item
    is a sheet or a list of sheets stacked in one column. Each symbol is spaced by the text its
    outside labels and its top pins take (cs.ext), so no label meets a neighbour or a heading.

    Equivalent boxes look alike: every box in a stacked column takes the column's width, and
    widths come in steps of width_step. Every stack level of every row sits in a band of its own
    (BAND), so the plot reads in the page order whatever the boxes' heights. The layout fails
    (SystemExit) instead of letting a symbol, label or file name reach the frame or the title
    block. Returns the bottom y of the last row; the headings are kept in sheet.headings.

    A column may leave a stack level empty (None): its next box sits in the next band, below a
    shorter neighbour's level or the notes box (draw_root checks the notes against every box)."""
    W, H = frame(sheet)
    tx0, ty0, _, _ = tb_box(sheet)
    x_max, y_max = W - MARGIN - CLEAR, H - MARGIN - CLEAR
    by = {cs.sheet: cs for cs in sheet.children}
    sheet.headings = []
    y = y0
    last_band = None
    for title, items in rows:
        cols = [[by[s] if s is not None else None for s in (it if isinstance(it, list) else [it])] for it in items]
        for col in cols:
            w = max(cs.w for cs in col if cs is not None)
            w = snap(width_step * -(-round(w / width_step, 6) // 1)) if w > 30.48 else w
            for cs in col:
                if cs is not None:
                    cs.w = w
        sheet.headings.append((title, x0, y))
        top = snap(y + head + max(c[0].ext["top"] for c in cols if c[0] is not None))
        # stacked symbols share one line per stack level across the row; each level in a band of
        # its own, below the previous level's band
        lines = []
        for k in range(max(len(c) for c in cols)):
            ln = top if k == 0 else snap(max(lines[k - 1] + 2.54 + (c[k - 1].h if c[k - 1] else 0.0) + 5.08
                                              + (c[k].ext["top"] if c[k] else 0.0) for c in cols if len(c) > k))
            while last_band is not None and _band(ln + 2.54) <= last_band:
                ln = snap(ln + 1.27)
            lines.append(ln)
            last_band = _band(ln + 2.54)
            if config.get().layout_debug:
                print(f"layout: root row {title[:20]!r} level {k}: line {ln:.1f}")
        x = x0
        placed = []
        ends = {}       # the previous column's file name ends, by stack level
        for col in cols:
            # KiCad prints "File: <Sheetfile>" under each box from its left edge: a long one (a block's folder)
            # outgrows a narrow box, and the next column's box on the same stack level starts after it
            x = max([x] + [ends[k] + G for k, cs in enumerate(col) if cs is not None and k in ends])
            le = max(cs.ext["left"] for cs in col if cs is not None)
            re_ = max(cs.ext["right"] for cs in col if cs is not None)
            w = next(cs.w for cs in col if cs is not None)
            cx = snap(x + le)
            if cx + w + re_ > x_max:
                raise SystemExit(f"schematic generator: row {title!r} does not fit the root sheet")
            for k, cs in enumerate(col):
                if cs is None:
                    continue
                cs.x, cs.y = cx, snap(lines[k] + 2.54)   # sheet name above
                cy = cs.y + cs.h + 5.08                    # file name below the box
                # the frame, and the title block in the lower right corner
                bottom = ty0 - CLEAR if cs.x + w + re_ > tx0 - CLEAR else y_max
                if cy > bottom:
                    raise SystemExit(f"schematic generator: {cs.sheet.name} reaches y {cy:.1f} mm on the root, "
                                     f"below {bottom:.1f} mm (frame or title block)")
            placed.append((col, cy))
            if config.get().layout_debug:
                print(f"layout: root column at x {cx:.1f}: le {le:.1f} w {w:.1f} re {re_:.1f}: "
                      + ", ".join(cs.sheet.name.split(".")[0] for cs in col if cs is not None))
            ends = {k: cx + len("File: " + cs.sheet.sheetfile()) * FILE_CHAR
                    for k, cs in enumerate(col) if cs is not None}
            x = cx + w + re_ + hgap
        y = snap(max(cy for _, cy in placed) + gap)
    return y


def check_reading(sheet):
    """The page numbers equal the order the plot reads in (the page-order check's own key)."""
    on = sorted(sheet.children, key=lambda cs: (_band(cs.y), cs.x))
    pages = [int(cs.sheet.page) for cs in on]
    if pages != sorted(pages):
        raise SystemExit("schematic generator: the root reads in a different order than its page numbers: "
                         + ", ".join(f"{cs.sheet.name}:{cs.sheet.page}" for cs in on))


def layout_column(parent, start=30.48, x=25.4, y_max=180.0):
    """Sub-sheets in columns from the left, each below the previous one's file name and above the
    next one's top pins; a new column starts when the next symbol would pass y_max."""
    y, cols, col = start, [], []
    for cs in parent.children:
        need = cs.ext["top"] + 2.54 + cs.h
        if col and y + need > y_max:
            cols.append(col)
            col, y = [], start
        y = snap(y + cs.ext["top"] + 2.54)
        col.append((cs, y))
        y += cs.h + 7.62
    cols.append(col)
    for col in cols:
        le = max(cs.ext["left"] for cs, _ in col)
        for cs, cy in col:
            cs.x, cs.y = snap(x + le), cy
        fw = max(len("File: " + cs.sheet.sheetfile()) * FILE_CHAR for cs, _ in col)    # printed under each box
        x = snap(x + le + max(max(cs.w for cs, _ in col) + max(cs.ext["right"] for cs, _ in col), fw) + 7.62)


def draw_root(root, lines, notes_w=99.06):
    """The root's row headings and its Notes box (`lines`) at the right end of the second row, clear of
    its symbols, so the bottom row keeps the space above the title block for blocks; fails when a box in
    an empty stack level (layout_rows) meets the notes."""
    for title, x, y in root.headings:
        root.text(title, x, y, size=2.54)
    notes_y = root.headings[1][2] + 5.08
    corner_notes(root, w=notes_w, y=notes_y, right=frame(root)[0] - MARGIN - CLEAR, lines=lines)
    h = G * -(-((len(lines) + 1) * 2.03 + 3.81) // G)      # as corner_notes sizes the box
    nx1 = frame(root)[0] - MARGIN - CLEAR
    nx0, ny0, ny1 = nx1 - notes_w, notes_y, notes_y + h
    for cs in root.children:
        bx0, by0 = cs.x - cs.ext["left"], cs.y - 3.81 - cs.ext["top"]
        bx1, by1 = cs.x + cs.w + cs.ext["right"], cs.y + cs.h + 5.08
        if bx0 < nx1 and bx1 > nx0 and by0 < ny1 and by1 > ny0:
            raise SystemExit(f"schematic generator: {cs.sheet.name} meets the root notes")
