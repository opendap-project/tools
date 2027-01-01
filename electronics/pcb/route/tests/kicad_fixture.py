"""KiCad side of the route tests, run with KiCad's Python by test_kicad.py: builds a fixture board in code and
checks kicadboard.py's apply, digest and areas on it. Prints one JSON document of what it found."""

# SPDX-FileCopyrightText: 2026 The OpenDAP Project
# SPDX-License-Identifier: GPL-3.0-or-later

import json
import os
import sys
import tempfile

import pcbnew

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import kicadboard  # noqa: E402

LAYERS = ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"]


def mm(v):
    return pcbnew.FromMM(v)


def rect_area(b, name, r, layers):
    z = pcbnew.ZONE(b)
    z.SetIsRuleArea(True)
    z.SetZoneName(name)
    ls = pcbnew.LSET()
    for L in layers:
        ls.AddLayer(b.GetLayerID(L))
    z.SetLayerSet(ls)
    o = z.Outline()
    o.NewOutline()
    for x, y in ((r[0], r[1]), (r[2], r[1]), (r[2], r[3]), (r[0], r[3])):
        o.Append(mm(x), mm(y))
    b.Add(z)


def board(path):
    b = pcbnew.BOARD()
    b.SetCopperLayerCount(4)
    for name in ("SIG", "/DDR DQ0", "GND"):
        b.Add(pcbnew.NETINFO_ITEM(b, name))
    nets = b.GetNetsByName()
    for ref, x in (("R1", 5.0), ("R2", 15.0)):
        fp = pcbnew.FOOTPRINT(b)
        fp.SetReference(ref)
        fp.SetPosition(pcbnew.VECTOR2I(mm(x), mm(5)))
        for num, dx, net in (("1", -0.5, "SIG"), ("2", 0.5, "/DDR DQ0")):
            pad = pcbnew.PAD(fp)
            pad.SetNumber(num)
            pad.SetShape(pcbnew.PAD_SHAPE_RECTANGLE)
            pad.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
            pad.SetSize(pcbnew.VECTOR2I(mm(0.5), mm(0.6)))
            pad.SetLayerSet(pad.SMDMask())
            pad.SetPosition(pcbnew.VECTOR2I(mm(x + dx), mm(5)))
            pad.SetNet(nets[net])
            fp.Add(pad)
        b.Add(fp)
    rect_area(b, "ZONE_A", (0, 0, 10, 10), LAYERS)
    rect_area(b, "ZONE_B", (10, 0, 20, 10), LAYERS)
    rect_area(b, "ZONE_CORRIDOR", (8, 4, 12, 6), ["F.Cu"])
    b.Save(path)


def main():
    d = tempfile.mkdtemp()
    bp = os.path.join(d, "fx.kicad_pcb")
    board(bp)
    out = {"digest": kicadboard.digest(bp)}
    profile = json.load(open(sys.argv[1]))
    route = json.load(open(sys.argv[2]))
    op = os.path.join(d, "out.kicad_pcb")
    kicadboard.apply(bp, sys.argv[2], sys.argv[1], op)
    b = pcbnew.LoadBoard(op)
    out["tracks"] = sum(1 for t in b.GetTracks() if t.Type() == pcbnew.PCB_TRACE_T)
    vias = [t for t in b.GetTracks() if t.Type() == pcbnew.PCB_VIA_T]
    out["vias"] = sorted([b.GetLayerName(v.TopLayer()), b.GetLayerName(v.BottomLayer()), v.GetViaType() ==
                          pcbnew.VIATYPE_MICROVIA, round(pcbnew.ToMM(v.GetDrillValue()), 3)] for v in vias)
    out["digest_after_apply"] = kicadboard.digest(op)
    op_again = os.path.join(d, "again.kicad_pcb")
    kicadboard.apply(bp, sys.argv[2], sys.argv[1], op_again)
    out["byte_identical"] = open(op, "rb").read() == open(op_again, "rb").read()
    # one track moved: only that track's lines change
    r_moved = json.load(open(sys.argv[2]))
    r_moved["tracks"][0]["points"][-1][0] += 0.5
    rm = os.path.join(d, "moved.json")
    json.dump(r_moved, open(rm, "w"))
    op_moved = os.path.join(d, "moved.kicad_pcb")
    kicadboard.apply(bp, rm, sys.argv[1], op_moved)
    import difflib
    a_lines, b_lines = open(op).read().splitlines(), open(op_moved).read().splitlines()
    out["moved_diff_lines"] = sum(1 for x in difflib.unified_diff(a_lines, b_lines, n=0)
                                  if x[:1] in "+-" and x[:3] not in ("+++", "---"))
    spec = os.path.join(d, "spec.json")
    json.dump({"prefix": "ZONE_", "corridor": "ZONE_CORRIDOR", "groups": {
        "ZONE_A": {"allowed": ["ZONE_A"]},
        "free": {"allowed": None, "forbid": [{"area": "ZONE_CORRIDOR", "kind": "wire_keepout"}]}}}, open(spec, "w"))
    ap = os.path.join(d, "areas.json")
    kicadboard.areas(bp, spec, ap)
    allres = json.load(open(ap))
    out["free"] = [(i["layer"], i["kind"]) for i in allres["free"]]
    res = {}
    for i in allres["ZONE_A"]:
        res.setdefault(i["layer"], []).append(i["polygon_mm"])
    def area(poly):
        return abs(sum(poly[i][0] * poly[i - 1][1] - poly[i - 1][0] * poly[i][1] for i in range(len(poly)))) / 2
    out["areas"] = {L: round(sum(area(p) for p in polys), 3) for L, polys in res.items()}
    out["route_vias"] = len(route["vias"])
    # A pour-class track becomes a filled zone along it, and no track.
    r2 = os.path.join(d, "pour.json")
    json.dump({"tracks": [{"net": "SIG", "layer": "F.Cu", "width_mm": 0.2, "pour_width_mm": 1.0,
                           "points": [[4.5, 5.0], [4.5, 8.0], [14.5, 8.0]]}], "vias": [],
               "zones": [{"net": "SIG", "layer": "B.Cu", "name": "RAIL",
                          "polygon_mm": [[4.0, 4.0], [16.0, 4.0], [16.0, 9.0], [4.0, 9.0]]}]}, open(r2, "w"))
    op2 = os.path.join(d, "pour.kicad_pcb")
    kicadboard.apply(bp, r2, sys.argv[1], op2, False, True)
    b = pcbnew.LoadBoard(op2)
    zones = [z for z in b.Zones() if not z.GetIsRuleArea()]
    out["pour"] = [(z.GetZoneName(), z.GetNetname(), b.GetLayerName(z.GetLayer()), z.IsFilled()) for z in zones]
    out["pour_tracks"] = len([t for t in b.GetTracks()])
    # A plane cut in two by another net's track on its layer: KiCad fills two islands, and islands() reports both.
    bi = os.path.join(d, "split.kicad_pcb")
    b = pcbnew.LoadBoard(bp)
    z = pcbnew.ZONE(b)
    z.SetLayer(b.GetLayerID("In1.Cu"))
    if not b.GetNetsByName().has_key("GND"):              # an unused net is not saved with the board
        b.Add(pcbnew.NETINFO_ITEM(b, "GND"))
    z.SetNet(b.GetNetsByName()["GND"])
    z.SetZoneName("GND_PLANE")
    z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_NEVER)
    o = z.Outline()
    o.NewOutline()
    for x, y in ((0, 0), (20, 0), (20, 10), (0, 10)):
        o.Append(mm(x), mm(y))
    b.Add(z)
    b.Save(bi)
    rs = os.path.join(d, "split.json")
    json.dump({"tracks": [{"net": "SIG", "layer": "In1.Cu", "width_mm": 0.2, "points": [[10.0, -1.0], [10.0, 11.0]]}],
               "vias": []}, open(rs, "w"))
    io = os.path.join(d, "islands.json")
    kicadboard.islands(bi, rs, sys.argv[1], io)
    isl = json.load(open(io))
    out["islands"] = {k: sorted(round(min(q[0] for q in r), 2) for r in v) for k, v in isl.items()}
    print(json.dumps(out))


main()
