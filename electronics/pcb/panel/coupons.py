"""odw pcb panel: draw the plan's TDR coupons on the panel board (pcbnew, KiCad's Python; run by build.py).

Each coupon: the line (a pair for a differential class) between two probe vias, a ground via on each side of
them at the configuration's pitch, a solid reference plane under it on each reference layer, the layers between
cut out under the line as the class gives, a same-layer ground pour at the class's coplanar gap (its
ground vias stitch it to the planes), and its name on
the silkscreen. The plan's frame (mm, +y up, the panel's centre) maps to KiCad through the panel's outline.
"""
import pcbnew


def _mm(v):
    return pcbnew.FromMM(v)


class Drawer:
    def __init__(self, board, cfg):
        self.b, self.c = board, cfg
        box = board.GetBoardEdgesBoundingBox()
        self.cx, self.cy = box.GetCenter().x, box.GetCenter().y
        self.lr = cfg["rails"]["sides"] == "lr"
        self.gnd = self.net("TDR_GND")
        self.zones = []

    def net(self, name):
        n = self.b.FindNet(name)
        if n is None:
            n = pcbnew.NETINFO_ITEM(self.b, name)
            self.b.Add(n)
        return n

    def pt(self, across, along):
        """A point from (across the rail, along it), in the plan's frame, to KiCad."""
        x, y = (across, along) if self.lr else (along, across)
        return pcbnew.VECTOR2I(self.cx + _mm(x), self.cy - _mm(y))

    def layer(self, name):
        return self.b.GetLayerID(name)

    def track(self, a, b, width, layer, net):
        t = pcbnew.PCB_TRACK(self.b)
        t.SetStart(a)
        t.SetEnd(b)
        t.SetWidth(_mm(width))
        t.SetLayer(self.layer(layer))
        t.SetNet(net)
        self.b.Add(t)

    def via(self, p, net):
        drill, pad = self.c["coupons"]["via_mm"]
        v = pcbnew.PCB_VIA(self.b)
        v.SetPosition(p)
        v.SetDrill(_mm(drill))
        v.SetWidth(_mm(pad))
        v.SetNet(net)
        self.b.Add(v)

    def plane(self, layer, rects):
        for x0, y0, x1, y1 in rects:
            z = pcbnew.ZONE(self.b)
            z.SetLayer(self.layer(layer))
            z.SetNet(self.gnd)
            z.SetLocalClearance(_mm(self.c["coupons"]["clearance_mm"]))
            z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
            z.SetMinThickness(_mm(0.1))
            ol = z.Outline()
            ol.NewOutline()
            for a, b in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
                ol.Append(self.pt(a, b))
            self.b.Add(z)
            self.zones.append(z)

    def coupon(self, k):
        c = self.c["coupons"]
        x, y0, y1, p, e = k["x"], k["y0"], k["y1"], c["pitch_mm"], c["end_mm"]
        half = c.get("plane_mm", 4.0) / 2
        area = (x - half, y0 - e, x + half, y1 + e)
        if k["diff"]:
            nets = [self.net("TDR_%s_P" % k["name"]), self.net("TDR_%s_N" % k["name"])]
            lines = [x - (k["width_mm"] + k["gap_mm"]) / 2, x + (k["width_mm"] + k["gap_mm"]) / 2]
            pads = [x - p / 2, x + p / 2]
            grounds = [x - 1.5 * p, x + 1.5 * p]
        else:
            nets, lines, pads, grounds = [self.net("TDR_%s" % k["name"])], [x], [x], [x - p, x + p]
        for net, lx, px in zip(nets, lines, pads):
            j = abs(px - lx)  # the 45-degree jog from the probe via to the line
            pts = [(px, y0), (lx, y0 + j), (lx, y1 - j), (px, y1)]
            for a, b in zip(pts, pts[1:]):
                if a != b:
                    self.track(self.pt(*a), self.pt(*b), k["width_mm"], k["layer"], net)
            for y in (y0, y1):
                self.via(self.pt(px, y), net)
        for gx in grounds:
            for y in (y0, y1):
                self.via(self.pt(gx, y), self.gnd)
        for ref in k["refs"]:
            self.plane(ref, [area])
        s = k["cutout_mm"] / 2
        for cut in k["cut"]:
            self.plane(cut, [(area[0], area[1], x - s, area[3]), (x + s, area[1], area[2], area[3])])
        if k["coplanar_mm"]:
            s = k["width_mm"] / 2 + k["coplanar_mm"]
            self.plane(k["layer"], [(area[0], area[1], x - s, area[3]), (x + s, area[1], area[2], area[3])])
        t = pcbnew.PCB_TEXT(self.b)
        t.SetText(k["name"])
        t.SetLayer(self.layer("F.SilkS"))
        t.SetTextSize(pcbnew.VECTOR2I(_mm(0.6), _mm(0.6)))
        t.SetTextThickness(_mm(0.1))
        t.SetPosition(self.pt(x + half - 0.5, (y0 + y1) / 2))
        t.SetTextAngle(pcbnew.EDA_ANGLE(90 if self.lr else 0, pcbnew.DEGREES_T))
        self.b.Add(t)


def draw(path, plan):
    board = pcbnew.LoadBoard(path)
    d = Drawer(board, plan["config"])
    for k in plan["coupons"]:
        d.coupon(k)
    zones = pcbnew.ZONES()  # only the coupons' zones: the boards' zones stay as they were filled
    for z in d.zones:
        zones.append(z)
    pcbnew.ZONE_FILLER(board).Fill(zones)
    board.Save(path)
