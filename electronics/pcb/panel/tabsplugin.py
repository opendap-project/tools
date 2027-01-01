"""odw pcb panel: the KiKit tabs plugin that places the plan's tabs (plan.choose_tabs) on every board of the panel.

Loaded by KiKit (tabs: type plugin, code tabsplugin.PlanTabs, arg the plan's JSON) in KiCad's Python.
"""
import json

from kikit.annotations import TabAnnotation
from kikit.common import fromMm
from kikit.plugin import TabsPlugin


def annotations(bounds, tabs):
    """KiKit tab annotations (origin on the edge, direction into the board) for one board's bounds, in KiCad's
    frame (+y down); a tab's "at" runs along its edge in the board's frame (+y up, from the board's centre)."""
    minx, miny, maxx, maxy = bounds
    cx, cy = (minx + maxx) / 2, (miny + maxy) / 2
    out = []
    for t in tabs:
        a, w = fromMm(t["at"]), fromMm(t["width"])
        origin, direction = {"left": ((minx, cy - a), (1, 0)), "right": ((maxx, cy - a), (-1, 0)),
                             "top": ((cx + a, miny), (0, 1)), "bottom": ((cx + a, maxy), (0, -1))}[t["edge"]]
        out.append(TabAnnotation(None, origin, direction, w))
    return out


class PlanTabs(TabsPlugin):
    def __init__(self, preset, userArg):
        super().__init__(preset, userArg)
        with open(userArg) as fh:
            self.plan = json.load(fh)

    def buildTabAnnotations(self, panel):
        panel.clearTabsAnnotations()
        for s in panel.substrates:
            s.annotations.extend(annotations(s.bounds(), self.plan["tabs"]))

    def buildTabs(self, panel):
        self.buildTabAnnotations(panel)
        return panel.buildTabsFromAnnotations(fromMm(self.plan["config"]["tabs"].get("fillet_mm", 0.0)))
