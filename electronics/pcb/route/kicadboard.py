"""The KiCad side of odw route, run with KiCad's Python (pcbnew): export a board's DSN, apply route data to it.

    kicadboard.py export BOARD OUT.dsn
    kicadboard.py digest BOARD
    kicadboard.py areas BOARD SPEC.json OUT.json
    kicadboard.py apply BOARD ROUTE.json PROFILE.json [--out OUT.kicad_pcb] [--keep] [--fill]

apply removes the board's tracks and vias (unless --keep) and adds the route data's: each track segment at its
width, each via as the profile's padstack, a via with a `stack` as its microvias, one per laser level, at the
same position. A through via of a net that is not a plane net drops its unused inner pads (KiCad's "remove
unconnected layers, keep start and end"). A track of a pour class becomes a zone (POUR_<net>) of the class's
pour width along it; --fill fills every zone at the end. Each new item's UUID is derived from what it is (net, layer,
geometry), so the same board and route data save the same file byte for byte (KiCad writes tracks in UUID
order) and a small change in the route data gives a small diff. The profile comes as JSON (the caller reads the
TOML). Python 3.9.
"""

# SPDX-FileCopyrightText: 2026 The OpenDAP Project
# SPDX-License-Identifier: GPL-3.0-or-later

import hashlib
import json
import os
import sys
import uuid

import pcbnew


def mm(v):
    return pcbnew.FromMM(float(v))


def V(x, y):
    return pcbnew.VECTOR2I(mm(x), mm(y))


def export(board_path, out):
    b = pcbnew.LoadBoard(board_path)
    if not pcbnew.ExportSpecctraDSN(b, out):
        raise SystemExit("odw route: KiCad could not export %s" % out)


def digest(board_path):
    """sha256 of what a route depends on: every footprint's reference, position, rotation, side and pad nets."""
    import hashlib
    b = pcbnew.LoadBoard(board_path)
    rows = []
    for fp in b.GetFootprints():
        pos = fp.GetPosition()
        pads = sorted("%s=%s" % (p.GetNumber(), p.GetNetname()) for p in fp.Pads())
        rows.append("%s %d %d %.3f %d %s" % (fp.GetReference(), pos.x, pos.y, fp.GetOrientationDegrees(),
                                            fp.GetLayer(), ",".join(pads)))
    return hashlib.sha256("\n".join(sorted(rows)).encode()).hexdigest()


def _polys(forb):
    forb.Fracture()
    out = []
    for k in range(forb.OutlineCount()):
        ch = forb.Outline(k)
        out.append([[pcbnew.ToMM(ch.CPoint(j).x), pcbnew.ToMM(ch.CPoint(j).y)] for j in range(ch.PointCount())])
    return out


def areas(board_path, spec_path, out):
    """Keep-out polygons per group from the board's named rule areas.

    spec: {"prefix": zone area prefix, "corridor": name, "groups": {key: {"allowed": [zone areas] or null,
    "forbid": [{"area": name, "layers": [..] or null, "kind": "keepout" | "wire_keepout" | "via_keepout"}]}}}.
    A group with allowed zones may not enter any other zone area (minus the corridors); each forbid entry adds
    its area. out: {key: [{"layer", "kind", "polygon_mm"}]} in mm, each polygon simple (KiCad's fracture)."""
    b = pcbnew.LoadBoard(board_path)
    with open(spec_path) as fh:
        spec = json.load(fh)
    cu = [b.GetLayerName(lid) for lid in b.GetEnabledLayers().CuStack()]
    polys = {}  # (name, layer) -> SHAPE_POLY_SET
    for i in range(b.GetAreaCount()):
        z = b.GetArea(i)
        if not z.GetIsRuleArea():
            continue
        for lid in z.GetLayerSet().CuStack():
            ps = polys.setdefault((z.GetZoneName(), b.GetLayerName(lid)), pcbnew.SHAPE_POLY_SET())
            ps.BooleanAdd(z.Outline())
    # Every pad, grown a little, is cut out of every keep-out: Freerouting drops a keep-out that encloses a
    # routable pin, and a pad hole in a keep-out lets no wire in that could not reach the pad anyway.
    pads = {}
    for fp in b.GetFootprints():
        for pad in fp.Pads():
            for lid in pad.GetLayerSet().CuStack():
                ps = pads.setdefault(b.GetLayerName(lid), pcbnew.SHAPE_POLY_SET())
                pad.TransformShapeToPolygon(ps, lid, pcbnew.FromMM(0.05), pcbnew.FromMM(0.005), pcbnew.ERROR_INSIDE)
    for ps in pads.values():
        ps.Simplify()

    def cut(forb, L):
        if L in pads:
            forb.BooleanSubtract(pads[L])
        return forb
    prefix, corridor = spec.get("prefix"), spec.get("corridor")
    zone_names = sorted({n for n, _ in polys if prefix and n.startswith(prefix)} - {corridor})
    res = {}
    for gkey, g in spec["groups"].items():
        items = []
        for L in cu:
            if g.get("allowed") is not None:
                forb = pcbnew.SHAPE_POLY_SET()
                for name in zone_names:
                    if name not in g["allowed"] and (name, L) in polys:
                        forb.BooleanAdd(polys[(name, L)])
                if (corridor, L) in polys:
                    forb.BooleanSubtract(polys[(corridor, L)])
                items += [{"layer": L, "kind": "keepout", "polygon_mm": p} for p in _polys(cut(forb, L))]
            for f in g.get("forbid", []):
                if (f["area"], L) in polys and (not f.get("layers") or L in f["layers"]):
                    forb = pcbnew.SHAPE_POLY_SET()
                    forb.BooleanAdd(polys[(f["area"], L)])
                    items += [{"layer": L, "kind": f.get("kind", "keepout"), "polygon_mm": p}
                              for p in _polys(cut(forb, L))]
        res[gkey] = items
    with open(out, "w") as fh:
        json.dump(res, fh)


def via_type(order, a, b):
    i, j = sorted((order.index(a), order.index(b)))
    if i == 0 and j == len(order) - 1:
        return pcbnew.VIATYPE_THROUGH
    if j - i == 1:
        return pcbnew.VIATYPE_MICROVIA
    return pcbnew.VIATYPE_BLIND if i == 0 or j == len(order) - 1 else pcbnew.VIATYPE_BURIED


# Every item apply adds takes a UUID derived from what it is (net, layer, geometry), so a rebuild with no change
# saves the same file and a small change in the route data changes only the items it touches.
NAMESPACE = uuid.UUID("5d0b7e2a-6f1c-4c39-9a51-0d7a3c1f2e64")


def stable_uuid(item, key, seen):
    n = seen.get(key, 0)
    seen[key] = n + 1
    item.SetUuid(pcbnew.KIID(str(uuid.uuid5(NAMESPACE, "%s#%d" % (key, n)))))


def add_via(board, order, net, at, layers, pad, drill, plane_nets, seen=None):
    v = pcbnew.PCB_VIA(board)
    vt = via_type(order, *layers)
    v.SetViaType(vt)
    v.SetPosition(V(*at))
    v.SetLayerPair(board.GetLayerID(layers[0]), board.GetLayerID(layers[1]))
    v.SetWidth(mm(pad))
    v.SetDrill(mm(drill))
    v.SetNet(net)
    if vt == pcbnew.VIATYPE_THROUGH and net.GetNetname() not in plane_nets:
        ps = v.Padstack()
        ps.SetUnconnectedLayerMode(pcbnew.UNCONNECTED_LAYER_MODE_REMOVE_EXCEPT_START_AND_END)
        v.SetPadstack(ps)
    if seen is not None:
        stable_uuid(v, "via|%s|%.4f,%.4f|%s|%s|%s|%s" % (net.GetNetname(), at[0], at[1], layers[0], layers[1], pad, drill),
                    seen)
    board.Add(v)


def apply(board_path, route_path, profile_path, out=None, keep=False, fill=False):
    board = pcbnew.LoadBoard(board_path)
    with open(route_path, "rb") as fh:
        raw = fh.read()
    route = json.loads(raw)
    # items get UUIDs from what they are (stable_uuid); the seed only covers anything KiCad creates on its own
    pcbnew.KIID.SeedGenerator(int.from_bytes(hashlib.sha256(raw).digest()[:4], "big") or 1)
    seen = {}
    with open(profile_path) as fh:
        p = json.load(fh)
    order = p["copper_layers"]
    vias = {v["name"]: v for v in p["via"]}
    plane_nets = {pl["net"] for pl in p.get("plane", [])}
    # a through via keeps its inner pads on a net that has a plane: the profile's, a zone already on the board
    # or one the route data adds (a fill does not count as joined to a via whose pad on that layer is removed)
    plane_nets |= {z.GetNetname() for z in board.Zones() if not z.GetIsRuleArea()}
    plane_nets |= {z["net"] for z in route.get("zones", [])}
    if not keep:
        for t in list(board.GetTracks()):
            board.Remove(t)
        for z in list(board.Zones()):
            if not z.GetIsRuleArea() and z.GetZoneName().startswith(("POUR_", "ROUTE_")):
                board.Remove(z)
    nets = board.GetNetsByName()
    missing = set()

    def net(name):
        if nets.has_key(name):
            return nets[name]
        missing.add(name)
        return None
    pours = {}
    for t in route.get("tracks", []):
        n = net(t["net"])
        if n is None:
            continue
        lid = board.GetLayerID(t["layer"])
        if t.get("pour_width_mm"):
            # A pour class: the route becomes a zone of the pour width along it (the fill keeps clear of
            # other nets; the route's own clearance kept a corridor at least the route's width free).
            ps = pours.setdefault((t["net"], lid), pcbnew.SHAPE_POLY_SET())
            for (x1, y1), (x2, y2) in zip(t["points"], t["points"][1:]):
                s = pcbnew.PCB_TRACK(board)
                s.SetStart(V(x1, y1))
                s.SetEnd(V(x2, y2))
                s.SetWidth(mm(t["pour_width_mm"]))
                s.SetLayer(lid)
                s.TransformShapeToPolygon(ps, lid, 0, mm(0.005), pcbnew.ERROR_INSIDE)
            continue
        for (x1, y1), (x2, y2) in zip(t["points"], t["points"][1:]):
            s = pcbnew.PCB_TRACK(board)
            s.SetStart(V(x1, y1))
            s.SetEnd(V(x2, y2))
            s.SetWidth(mm(t["width_mm"]))
            s.SetLayer(lid)
            s.SetNet(n)
            stable_uuid(s, "track|%s|%s|%.4f,%.4f|%.4f,%.4f|%s" % (t["net"], t["layer"], x1, y1, x2, y2, t["width_mm"]),
                        seen)
            board.Add(s)
    for v in route.get("vias", []):
        n = net(v["net"])
        if n is None:
            continue
        spec = vias[v["via"]]
        for part in spec.get("stack") or [spec]:
            add_via(board, order, n, v["at"], part["layers"], part["pad_mm"], part["drill_mm"], plane_nets, seen)
    for (name, lid), ps in sorted(pours.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        ps.Simplify()
        z = pcbnew.ZONE(board)
        z.SetLayer(lid)
        z.SetNet(nets[name])
        z.SetZoneName("POUR_" + name.strip("/").replace("/", "_"))
        z.SetAssignedPriority(p.get("pour_priority", 10))
        z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
        z.SetMinThickness(mm(p.get("pour_min_width_mm", 0.1)))
        z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
        z.Outline().Append(ps)
        stable_uuid(z, "zone|%s|%s" % (z.GetZoneName(), lid), seen)
        board.Add(z)
    for i, zd in enumerate(route.get("zones", [])):
        n = net(zd["net"])
        if n is None:
            continue
        z = pcbnew.ZONE(board)
        z.SetLayer(board.GetLayerID(zd["layer"]))
        z.SetNet(n)
        z.SetZoneName("ROUTE_" + zd.get("name", "%s_%d" % (zd["net"].strip("/").replace("/", "_"), i)))
        z.SetAssignedPriority(zd.get("priority", p.get("pour_priority", 10)))
        z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
        z.SetMinThickness(mm(zd.get("min_width_mm", p.get("pour_min_width_mm", 0.1))))
        z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
        o = z.Outline()
        for ring in zd["polygon_mm"] if isinstance(zd["polygon_mm"][0][0], list) else [zd["polygon_mm"]]:
            o.NewOutline()
            for x, y in ring:
                o.Append(V(x, y))
        stable_uuid(z, "zone|%s|%s" % (z.GetZoneName(), zd["layer"]), seen)
        board.Add(z)
    if fill:
        pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    if missing:
        raise SystemExit("odw route: nets not on the board: %s" % ", ".join(sorted(missing)[:10]))
    board.Save(out or board_path)


def islands(board_path, route_path, profile_path, out):
    """Each [[plane]] net's filled islands on each of its layers once the route data is applied and every zone
    filled, from KiCad's own fill: {"<net>|<layer>": [ring, ...]}, one outer ring per island in page mm (its holes
    left out). A net with no zone on a layer has no key. Written to out as JSON."""
    tmp = out + ".kicad_pcb"
    apply(board_path, route_path, profile_path, tmp, keep=True, fill=True)
    board = pcbnew.LoadBoard(tmp)
    with open(profile_path) as fh:
        p = json.load(fh)
    res = {}
    for pl in p.get("plane", []):
        for name in pl["layers"]:
            lid = board.GetLayerID(name)
            zones = [z for z in board.Zones() if not z.GetIsRuleArea() and z.GetNetname() == pl["net"]
                     and z.IsOnLayer(lid)]
            if not zones:
                continue
            rings = []
            for z in zones:
                ps = z.GetFilledPolysList(lid)
                for i in range(ps.OutlineCount()):
                    o = ps.COutline(i)
                    rings.append([[round(pcbnew.ToMM(o.CPoint(j).x), 6), round(pcbnew.ToMM(o.CPoint(j).y), 6)]
                                  for j in range(o.PointCount())])
            res["%s|%s" % (pl["net"], name)] = rings
    os.remove(tmp)
    with open(out, "w") as fh:
        json.dump(res, fh)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["export"] and len(a) == 3:
        export(a[1], a[2])
    elif a[:1] == ["areas"] and len(a) == 4:
        areas(a[1], a[2], a[3])
    elif a[:1] == ["digest"] and len(a) == 2:
        print(digest(a[1]))
    elif a[:1] == ["islands"] and len(a) == 5:
        islands(a[1], a[2], a[3], a[4])
    elif a[:1] == ["apply"] and len(a) >= 4:
        out = a[a.index("--out") + 1] if "--out" in a else None
        apply(a[1], a[2], a[3], out, "--keep" in a, "--fill" in a)
    else:
        raise SystemExit("usage: kicadboard.py export BOARD OUT.dsn | apply BOARD ROUTE.json PROFILE.json [--out F] | "
                         "islands BOARD ROUTE.json PROFILE.json OUT.json")
