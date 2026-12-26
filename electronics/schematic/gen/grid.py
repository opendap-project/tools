"""The schematic grid, text widths and pin/label directions, shared by the sheet writer, its wiring and the
drawing helpers."""

from __future__ import annotations

import math

G = 1.27
CHAR = 1.16          # mm per character of 1.27 mm stroke text (upper case, measured on plots)
FILE_CHAR = 1.1      # mm per character of a 1.27 mm file name (lower case: 1.03 to 1.05 measured on plots)

def snap(v):
    return round(round(v / G) * G, 4)


def snap_down(v):
    """Down to the grid point at or before v: a box that must stay inside an edge."""
    return round(math.floor(round(v / G, 6)) * G, 4)


def snap_up(v):
    """Up to the next grid point: a spacing that must clear text never rounds down (CRAFT-175)."""
    return round(math.ceil(round(v / G, 6)) * G, 4)


DIR = {(1, 0): "right", (-1, 0): "left", (0, -1): "up", (0, 1): "down"}
LABEL_ANGLE = {"right": 0, "up": 90, "left": 180, "down": 270}
PIN_DIRECTION = {"output": "out", "power_out": "out", "input": "in", "power_in": "in",
                 "bidirectional": "bi", "tri_state": "bi", "open_collector": "bi", "open_emitter": "bi",
                 "passive": "pas", "unspecified": "pas", "free": "pas", "no_connect": "pas"}
