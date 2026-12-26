"""The floorplan study board, built with pcbnew (KiCad's Python 3.9) from a floorplan configuration.

Frame: the configuration's device frame (origin at the board centre, +y towards the top edge), drawn in
KiCad at `origin` with KiCad's y pointing down. Creation order is fixed (outline, zones, corridors, rule
areas, graphics, zone labels, parts, holes) and KiCad's id generator is seeded, so the same configuration
writes the same board.
"""
import os

import pcbnew


def mm(v):
    return int(round(v * 1e6))


class Board:
    def __init__(self, cfg, kicad_lib):
        self.cfg, self.lib, self.fps = cfg, kicad_lib, {}
        self.ox, self.oy = cfg["origin"]
        self.hw, self.hh = cfg["outline"][0] / 2, cfg["outline"][1] / 2
        self.n = cfg["copper_layers"]
        self.front = set(cfg["front_layers"])
        self.board = pcbnew.BOARD()
        self.board.SetCopperLayerCount(self.n)

    def P(self, x, y):
        return pcbnew.VECTOR2I(mm(self.ox + x), mm(self.oy - y))

    def layer(self, name):
        return self.board.GetLayerID(name)

    def cu_layers(self, which):
        if which is None:
            return pcbnew.LSET.AllCuMask(self.n)
        ls = pcbnew.LSET()
        if which == "front":
            for name in sorted(self.front):
                ls.AddLayer(self.layer(name))
        elif which == "back":
            ls.AddLayer(pcbnew.B_Cu)
        elif which in ("not_back", "inner_back"):
            for lid in pcbnew.LSET.AllCuMask(self.n).CuStack():
                if (which == "not_back" and lid != pcbnew.B_Cu) or \
                        (which == "inner_back" and self.board.GetLayerName(lid) not in self.front):
                    ls.AddLayer(lid)
        else:
            for name in which:
                ls.AddLayer(self.layer(name))
        return ls

    def rule_area(self, name, rect, layers=None):
        z = pcbnew.ZONE(self.board)
        z.SetIsRuleArea(True)
        z.SetZoneName(name)
        z.SetLayerSet(self.cu_layers(layers))
        for f in ("SetDoNotAllowTracks", "SetDoNotAllowVias", "SetDoNotAllowPads", "SetDoNotAllowFootprints"):
            getattr(z, f)(False)
        z.SetDoNotAllowZoneFills(False)
        o = z.Outline()
        o.NewOutline()
        x0, y0, x1, y1 = rect
        for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
            o.Append(self.P(x, y))
        self.board.Add(z)

    def rect(self, rect, layer, width=0.1):
        s = pcbnew.PCB_SHAPE(self.board)
        s.SetShape(pcbnew.SHAPE_T_RECT)
        s.SetStart(self.P(rect[0], rect[3]))
        s.SetEnd(self.P(rect[2], rect[1]))
        s.SetLayer(self.layer(layer))
        s.SetWidth(mm(width))
        self.board.Add(s)

    def text(self, x, y, msg, layer, size=0.8):
        t = pcbnew.PCB_TEXT(self.board)
        t.SetText(msg)
        t.SetPosition(self.P(x, y))
        t.SetLayer(self.layer(layer))
        t.SetTextSize(pcbnew.VECTOR2I(mm(size), mm(size)))
        t.SetTextThickness(mm(size / 8))
        self.board.Add(t)

    def _courtyard(self, fp, side):
        return fp.GetCourtyard(pcbnew.B_CrtYd if side == "B" else pcbnew.F_CrtYd).BBox()

    def _to_edge(self, fp, x, edge, side):
        """The rotation whose pads sit farthest from the edge (the nose faces it), then the courtyard on it."""
        best = None
        for r in (0, 90, 180, 270):
            fp.SetOrientationDegrees(r)
            cy = self._courtyard(fp, side)
            pads = [pcbnew.ToMM(pd.GetPosition().y) for pd in fp.Pads()]
            if edge == "bottom":    # KiCad y grows downward: the bottom edge is the largest y
                score = pcbnew.ToMM(cy.GetBottom()) - sum(pads) / len(pads)
            else:
                score = sum(pads) / len(pads) - pcbnew.ToMM(cy.GetTop())
            if best is None or score > best[0]:
                best = (score, r)
        fp.SetOrientationDegrees(best[1])
        cy = self._courtyard(fp, side)
        target = self.oy + self.hh if edge == "bottom" else self.oy - self.hh
        shift = target - pcbnew.ToMM(cy.GetBottom() if edge == "bottom" else cy.GetTop())
        cx = (pcbnew.ToMM(cy.GetLeft()) + pcbnew.ToMM(cy.GetRight())) / 2
        fp.Move(pcbnew.VECTOR2I(mm(self.ox + x - cx), mm(shift)))

    def footprint(self, p):
        fp = pcbnew.FootprintLoad(os.path.join(self.lib, "footprints", p["lib"] + ".pretty"), p["footprint"])
        if fp is None:
            raise ValueError("footprint %s:%s not found in %s" % (p["lib"], p["footprint"], self.lib))
        fp.SetReference(p["ref"])
        fp.SetFPIDAsString(p["lib"] + ":" + p["footprint"])
        self.board.Add(fp)
        edge = p.get("edge")
        y0 = 0.0 if edge else p["y"]
        fp.SetPosition(self.P(p["x"], y0))
        if p["side"] == "B":
            fp.Flip(self.P(p["x"], y0), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)
        if edge:
            self._to_edge(fp, p["x"], edge, p["side"])
        elif p.get("rot"):
            fp.SetOrientationDegrees(p["rot"])
        for k, v in p.get("fields", {}).items():
            fp.SetField(k, v)
            fp.GetField(k).SetVisible(False)
        fp.Reference().SetVisible(False)
        fp.Value().SetVisible(False)
        # one net per part: no wiring; pads of one part are not each other's foreign copper
        name = p.get("net") or ("P_" + p["ref"])
        net = self.board.FindNet(name)
        if net is None:
            net = pcbnew.NETINFO_ITEM(self.board, name)
            self.board.Add(net)
        for pd in fp.Pads():
            if pd.GetAttribute() != pcbnew.PAD_ATTRIB_NPTH:
                pd.SetNet(net)
        self.fps[p["ref"]] = fp

    def hole(self, ref, x, y, d):
        fp = pcbnew.FOOTPRINT(self.board)
        fp.SetReference(ref)
        fp.SetValue("MountingHole_%gmm" % d)
        fp.Reference().SetVisible(False)
        fp.Value().SetVisible(False)
        fp.SetPosition(self.P(x, y))
        fp.SetAttributes(pcbnew.FP_EXCLUDE_FROM_POS_FILES | pcbnew.FP_EXCLUDE_FROM_BOM)
        pad = pcbnew.PAD(fp)
        pad.SetAttribute(pcbnew.PAD_ATTRIB_NPTH)
        pad.SetShape(pcbnew.PAD_SHAPE_CIRCLE)
        pad.SetSize(pcbnew.VECTOR2I(mm(d), mm(d)))
        pad.SetDrillSize(pcbnew.VECTOR2I(mm(d), mm(d)))
        pad.SetLayerSet(pad.UnplatedHoleMask())
        pad.SetPosition(self.P(x, y))
        fp.Add(pad)
        self.board.Add(fp)

    def build(self):
        c = self.cfg
        self.rect((-self.hw, -self.hh, self.hw, self.hh), "Edge.Cuts", c.get("edge_width", 0.05))
        for name, zone in c["zones"].items():
            for part in zone:
                self.rule_area("ZONE_" + name, part["rect"], part.get("layers"))
        for rect in c.get("corridors", {}).values():
            self.rule_area("ZONE_CORRIDOR", rect)
        for a in c.get("area", []):
            self.rule_area(a["name"], a["rect"], a.get("layers"))
        for g in c.get("graphic", []):
            if g["kind"] == "rect":
                self.rect(g["rect"], g["layer"], g.get("width", 0.1))
            else:
                self.text(g["x"], g["y"], g["text"], g["layer"], g.get("size", 0.8))
        lab = c.get("zone_labels")
        if lab:
            for name, zone in c["zones"].items():
                r = zone[0]["rect"]
                self.text((r[0] + r[2]) / 2, (r[1] + r[3]) / 2, name, lab["layer"], lab["size"])
        for p in c.get("part", []):
            self.footprint(p)
        for i, h in enumerate(c.get("holes", []), 1):
            self.hole("H%d" % i, h[0], h[1], c.get("hole_diameter", 2.2))

    def courtyards(self):
        """{ref: courtyard bounding-box area in mm²} of the placed parts."""
        out = {}
        for ref, fp in self.fps.items():
            bb = fp.GetCourtyard(pcbnew.F_CrtYd if not fp.IsFlipped() else pcbnew.B_CrtYd).BBox()
            out[ref] = pcbnew.ToMM(bb.GetWidth()) * pcbnew.ToMM(bb.GetHeight())
        return out

    def save(self, path):
        pcbnew.SaveBoard(path, self.board)
