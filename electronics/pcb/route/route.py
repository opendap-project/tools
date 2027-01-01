"""odw route: route a KiCad board in stages with the pinned Freerouting, as reproducible data.

    route.py install [--check]
    route.py dsn BOARD PROFILE.toml [--stage S] [--wiring ROUTE.json] --out OUT.dsn
    route.py run BOARD PROFILE.toml [--stage S] [--wiring ROUTE.json] --out ROUTE.json
                 [--passes N] [--heap SIZE] [--max-minutes M] [--load-pause HIGH:LOW|off] [--keep DIR]
    route.py apply BOARD ROUTE.json PROFILE.toml [--out OUT.kicad_pcb] [--keep-copper] [--fill]
    route.py merge OUT.json ROUTE.json...
    route.py report ROUTE.json PROFILE.toml [--json]

run exports the board's DSN with KiCad (the board's .kicad_pro must sit beside it), rewrites it for the stage
(dsn.py) with the board's own rules as floors (boardrules.py: the project's minimums and class clearances, the
.kicad_dru's track constraints, a keep-out band at the copper-to-edge clearance), runs Freerouting under nice with
one thread and a heap cap, starting once the load is below LOW and suspended while it is above HIGH (8:6 by
default), reads the session back (ses.py) and writes the stage's route data with the digest of
the placement it was routed against. apply writes route data into a board (kicadboard.py, KiCad's Python);
report checks the profile's [[match]] groups (lengths.py) and [[cut]] budgets (cuts.py) and exits 1 when one
fails; run also checks the cut budgets over the earlier stages' copper and its own (route.cut).
Exit status: 0 done, 1 a check failed or the router did not finish, 2 usage, input or tool error.
"""

# SPDX-FileCopyrightText: 2026 The OpenDAP Project
# SPDX-License-Identifier: GPL-3.0-or-later

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import tomllib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import boardrules  # noqa: E402
import dsn  # noqa: E402
import install as inst  # noqa: E402
import cuts  # noqa: E402
import lengths  # noqa: E402
import routeprofile as prof  # noqa: E402
import ses  # noqa: E402
import specctra  # noqa: E402

TOOL = "odw route"


def fail(code, msg, status=2):
    print("%s: error %s: %s" % (TOOL, code, msg), file=sys.stderr)
    sys.exit(status)


def opt(args, name, default=None):
    if name in args:
        i = args.index(name)
        if i + 1 >= len(args):
            fail("input.invalid", "%s needs a value" % name)
        v = args[i + 1]
        del args[i:i + 2]
        return v
    return default


def flag(args, name):
    if name in args:
        args.remove(name)
        return True
    return False


def load_profile(path):
    try:
        with open(path, "rb") as fh:
            return prof.check(tomllib.load(fh))
    except (OSError, tomllib.TOMLDecodeError, prof.ProfileError) as e:
        fail("profile.invalid", "%s: %s" % (path, e))


def kicad_python():
    return os.environ.get("KICAD_PYTHON") or "/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/" \
        "Versions/Current/bin/python3"


def kicad(*args):
    p = subprocess.run([kicad_python(), os.path.join(HERE, "kicadboard.py"), *args], capture_output=True, text=True)
    if p.returncode:
        fail("kicad.failed", (p.stderr.strip().splitlines() or ["KiCad's Python failed"])[-1])
    return p.stdout


def export_tree(board, work):
    raw = os.path.join(work, "board.kicad.dsn")
    kicad("export", board, raw)
    with open(raw) as fh:
        return specctra.parse(fh.read())


def board_rules(board, p):
    """The board's .kicad_pro and .kicad_dru rules (boardrules.py), reported on stderr; a routing rule the
    router cannot read stops the run unless the profile's [[unread_rule]] names it with its reason."""
    try:
        r = boardrules.load(board)
    except boardrules.BoardRulesError as e:
        fail("input.invalid", str(e))
    allowed = {u["rule"]: u["reason"] for u in p.get("unread_rule", [])}
    print(boardrules.summary(r), file=sys.stderr)
    for u in r["skipped"]:
        if u["rule"] in allowed:
            print("  not read (reviewed): %s: %s" % (u["rule"], allowed[u["rule"]]), file=sys.stderr)
    errs = boardrules.unread_errors(r, allowed)
    if errs:
        fail("profile.invalid", "; ".join(errs))
    return r


def report_classes(tree, p):
    print("nets per class: " + ", ".join("%s %d" % kv for kv in sorted(dsn.class_counts(tree, p).items())),
          file=sys.stderr)


def make_dsn(board, p, stage, wiring, out):
    rules = board_rules(board, p)
    tree = export_tree(board, os.path.dirname(os.path.abspath(out)))
    report_classes(tree, p)
    os.remove(os.path.join(os.path.dirname(os.path.abspath(out)), "board.kicad.dsn"))
    classes = dsn.net_classes(tree, p)
    try:
        dsn.rewrite(tree, p, stage, wiring, rules)
    except prof.ProfileError as e:
        fail("profile.invalid", str(e))
    with open(out, "w") as fh:
        fh.write(specctra.dump(tree) + "\n")
    return classes


def net_groups(tree, p, st):
    """{group key: (spec, [nets])} for the stage's nets: the zones their zone classes allow ([confine]) and the
    [[area_rule]] areas their classes may not enter. A group with neither has key '*'."""
    c = p.get("confine")
    rules = p.get("area_rule", [])
    groups = {}
    for cl in specctra.kids(specctra.kid(tree, "network"), "class"):
        names = cl[1].split(",")
        cls = prof.class_for(p, names)
        allowed = None
        if c and not any(n in c.get("shared", []) for n in names):
            zones = sorted(n for n in names if n.startswith(c["prefix"]) and n != c.get("corridor"))
            allowed = zones or None
        for n in cl[2:]:
            if isinstance(n, list) or not prof.in_stage(st, n, cls["name"] if cls else None):
                continue
            free = c and n in c.get("free_nets", [])
            forbid = [i for i, r in enumerate(rules) if n not in r.get("allowed_nets", [])
                      and not set(names) & set(r.get("allowed_classes", []))]
            a_ = None if free else allowed
            key = "+".join(a_) if a_ else "*"
            if forbid:
                key += "|" + ",".join(map(str, forbid))
            spec = {"allowed": a_, "forbid": [dict(area=rules[i]["area"], kind=rules[i].get("kind", "keepout"),
                                                   layers=rules[i].get("layers")) for i in forbid]}
            groups.setdefault(key, (spec, []))[1].append(n)
    return groups


def read_wiring(path):
    if not path:
        return None
    with open(path) as fh:
        return json.load(fh)


def load_gate(proc, state, high, low, load=os.getloadavg):
    """Suspend the router while the 1-minute load is above high, resume it below low (a shared machine).
    state: {"stopped": bool}; returns the new state."""
    l1 = load()[0]
    if not state["stopped"] and l1 > high:
        proc.send_signal(signal.SIGSTOP)
        state["stopped"] = True
        print("odw route: load %.1f > %g, router suspended" % (l1, high), file=sys.stderr)
    elif state["stopped"] and l1 < low:
        proc.send_signal(signal.SIGCONT)
        state["stopped"] = False
        print("odw route: load %.1f < %g, router resumed" % (l1, low), file=sys.stderr)
    return state


def wait_for_load(low, load=os.getloadavg, sleep=time.sleep):
    """Start only on a quiet machine: wait while the 1-minute load is at or above low."""
    while load()[0] >= low:
        print("odw route: load %.1f >= %g, waiting to start" % (load()[0], low), file=sys.stderr)
        sleep(60)


def freerouting(dsn_path, ses_path, passes, heap, max_minutes, log_path, pause=None):
    exe = inst.binary()
    if not exe.is_file():
        fail("freerouting.missing", "Freerouting is not installed: odw route install")
    if pause:
        wait_for_load(pause[1])
    cmd = ["nice", "-n", "10", str(exe), "-de", dsn_path, "-do", ses_path, "--router.autorouter.max_passes=%d" % passes,
           "--router.max_threads=1", "-Xmx" + heap]
    with open(log_path, "w") as log:
        proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        deadline = time.time() + max_minutes * 60 if max_minutes else None
        state, last = {"stopped": False}, 0.0
        while proc.poll() is None:
            if deadline and time.time() > deadline:
                if state["stopped"]:
                    proc.send_signal(signal.SIGCONT)
                proc.terminate()
                proc.wait(30)
                return "timeout"
            if pause and time.time() - last >= 20:
                state, last = load_gate(proc, state, *pause), time.time()
            time.sleep(2)
    return "done" if proc.returncode == 0 and os.path.isfile(ses_path) else "failed"


def route_once(tree, p, stage, wiring, work, tag, opts, extra_keepouts=None, only_nets=None):
    """One Freerouting run on a copy of the exported tree; the route data of only_nets (all when None)."""
    import copy
    t = copy.deepcopy(tree)
    classes = dsn.net_classes(t, p)
    q = copy.deepcopy(p)
    if only_nets is not None:
        keep = set(only_nets)
        q.setdefault("stage", []).append({"name": "_group", "names": sorted(keep),
                                          "planes": opts.get("planes", True)})
        stage = "_group"
    if extra_keepouts:
        q.setdefault("keepout", []).extend(extra_keepouts)
    try:
        dsn.rewrite(t, q, stage, wiring, opts.get("rules"))
    except prof.ProfileError as e:
        fail("profile.invalid", str(e))
    d, s, log = (os.path.join(work, tag + ext) for ext in (".dsn", ".ses", ".log"))
    with open(d, "w") as fh:
        fh.write(specctra.dump(t) + "\n")
    state = freerouting(d, s, opts["passes"], opts["heap"], opts["max_minutes"], log,
                        opts.get("pause"))
    if state != "done":
        fail("freerouting." + state, "the router did not finish (%s); log %s" % (tag, log), 1)
    with open(s) as fh:
        data = ses.read(specctra.parse(fh.read()), p, classes)
    if only_nets is not None:
        keep = set(only_nets) | ({pl["net"] for pl in p.get("plane", [])} if opts.get("planes_once") else set())
        data["tracks"] = [x for x in data["tracks"] if x["net"] in keep]
        data["vias"] = [x for x in data["vias"] if x["net"] in keep]
    check_necks(data, p, classes, opts.get("rules"), log)
    return data


def check_necks(data, p, classes, rules, log):
    """Tracks the router necked down keep their narrower width (ses.read); one a class does not allow, or under
    the allowance or the board's width floor, stops the run (route.neckdown)."""
    necks = [t for t in data["tracks"] if "neck_from_mm" in t]
    if not necks:
        return
    with open(log, errors="replace") as fh:
        fallback = "auto-neckdown" in fh.read()
    print("necked-down tracks: %d%s" % (len(necks), " (Freerouting's auto-neckdown fallback: routing stayed "
                                         "incomplete)" if fallback else ""), file=sys.stderr)

    def floor(cname, layer):
        return boardrules.floor(rules, [cname or "Default"], layer)[0] if rules else 0.0
    errs = ses.neck_errors(data, p, floor, classes)
    if errs:
        fail("route.neckdown", "; ".join(errs) + "; log %s" % log, 1)


def print_cuts(results, out=sys.stdout):
    for c in results:
        print("%-6s cut %-28s %-7s %3d of %3d  %s" % (c["verdict"].lower(), c["cut"], c["layer"], c["crossings"],
                                                      c["capacity"], "; ".join(c["why"])), file=out)


def cut_failed(results):
    return any(c["verdict"] == "FAIL" for c in results)


def keepouts_for(board, groups, p, work):
    c = p.get("confine") or {}
    spec = {"prefix": c.get("prefix"), "corridor": c.get("corridor"),
            "groups": {k: v[0] for k, v in groups.items() if k != "*"}}
    sp, op = os.path.join(work, "areas-spec.json"), os.path.join(work, "areas.json")
    with open(sp, "w") as fh:
        json.dump(spec, fh)
    kicad("areas", board, sp, op)
    with open(op) as fh:
        res = json.load(fh)
    return {k: [{"layers": [i["layer"]], "kind": i["kind"], "polygon_mm": i["polygon_mm"]} for i in items
                if i["layer"] in p["signal_layers"] or i["kind"] != "wire_keepout"]
            for k, items in res.items()}


def plane_islands(board, p, wiring, work):
    """The profile with each [[plane]] that the board fills as a zone replaced by that zone's islands, as KiCad fills
    it with the wiring so far (kicadboard.islands): a plane drawn over the whole outline tells the router every via
    of its net reaches every other, while the fill is cut into islands by the other nets' copper on its layer, so a
    connection between two islands would never be routed. A plane with no zone on the board keeps the outline."""
    if not p.get("plane"):
        return p
    wj, out = os.path.join(work, "islands-wiring.json"), os.path.join(work, "islands.json")
    with open(wj, "w") as fh:
        json.dump({k: wiring.get(k, []) for k in ("tracks", "vias", "zones")}, fh)
    pj = profile_json(p)
    try:
        kicad("islands", board, wj, pj, out)
    finally:
        os.remove(pj)
    with open(out) as fh:
        isl = json.load(fh)
    return dict(p, plane=split_planes(p["plane"], isl))


def split_planes(planes, isl):
    """[[plane]] entries, one per layer and island: isl {"<net>|<layer>": [ring, ...]} (page mm) replaces a plane's
    outline on that layer; a layer with no entry keeps the plane as it is."""
    out = []
    for pl in planes:
        for L in pl["layers"]:
            rings = isl.get("%s|%s" % (pl["net"], L))
            if rings is None:
                out.append(dict(pl, layers=[L]))
            else:
                out += [dict(pl, layers=[L], polygon_mm=[list(q) for q in r]) for r in rings if len(r) >= 3]
    return out


def cmd_run(a):
    stage = opt(a, "--stage")
    wiring = opt(a, "--wiring")
    out = opt(a, "--out")
    opts = {"passes": int(opt(a, "--passes", "20")),
            "heap": opt(a, "--heap", "4g"), "max_minutes": float(opt(a, "--max-minutes", "0"))}
    pause = opt(a, "--load-pause", "8:6")
    if pause != "off":
        try:
            hi, lo = (float(v) for v in pause.split(":"))
        except ValueError:
            fail("input.invalid", "--load-pause HIGH:LOW, for example 8:6")
        opts["pause"] = (hi, lo)
    keep = opt(a, "--keep")
    if len(a) != 2 or not out:
        fail("input.invalid", "run BOARD PROFILE.toml --out ROUTE.json")
    board, ppath = a
    p = load_profile(ppath)
    opts["rules"] = board_rules(board, p)
    work = keep or tempfile.mkdtemp(prefix="odw-route-")
    os.makedirs(work, exist_ok=True)
    tree = export_tree(board, work)
    report_classes(tree, p)
    st = prof.stage(p, stage) if stage else None
    opts["planes"] = (st or {}).get("planes", True)
    acc = read_wiring(wiring) or {"tracks": [], "vias": []}
    p = plane_islands(board, p, acc, work)
    if "confine" not in p and not p.get("area_rule"):
        data = route_once(tree, p, stage, acc, work, "stage", opts)
    else:
        groups = net_groups(tree, p, st)
        kos = keepouts_for(board, groups, p, work)
        data = {"tracks": [], "vias": []}
        order = sorted(groups, key=lambda k: (-len(groups[k][1]), k))
        for i, k in enumerate(order):
            opts["planes_once"] = i == 0 and opts["planes"]
            part = route_once(tree, p, None, ses.merge(acc, data), work, "group%02d" % i, opts,
                              kos.get(k), groups[k][1])
            print("group %s: %d nets, %d tracks, %d vias" % (k, len(groups[k][1]), len(part["tracks"]),
                                                              len(part["vias"])), file=sys.stderr)
            data = ses.merge(data, part)
    data = {"schema": ses.SCHEMA, "stage": stage, "tracks": data["tracks"], "vias": data["vias"],
            "placement_digest": kicad("digest", board).strip()}
    with open(out, "w") as fh:
        json.dump(data, fh, indent=1, sort_keys=True)
        fh.write("\n")
    if not keep:
        shutil.rmtree(work)
    print("%s: %d tracks, %d vias -> %s" % (stage or "all", len(data["tracks"]), len(data["vias"]), out))
    # the cut budgets hold over every stage so far: the earlier stages' copper and this one's
    results = cuts.check(ses.merge(acc, data), p)
    print_cuts(results, sys.stderr)
    if cut_failed(results):
        fail("route.cut", "a [[cut]] budget is exceeded (the route data is written: %s)" % out, 1)


def profile_json(p):
    fd, path = tempfile.mkstemp(suffix=".json")
    with os.fdopen(fd, "w") as fh:
        json.dump(p, fh)
    return path


def main(argv):
    a = list(argv)
    if not a or a[0] in ("-h", "--help", "help"):
        print(__doc__.strip())
        return 0 if a else 2
    cmd = a.pop(0)
    if cmd == "install":
        code, msg = inst.install(check=flag(a, "--check"))
        print(msg, file=sys.stdout if code == 0 else sys.stderr)
        return code
    if cmd == "dsn":
        stage, wiring, out = opt(a, "--stage"), opt(a, "--wiring"), opt(a, "--out")
        if len(a) != 2 or not out:
            fail("input.invalid", "dsn BOARD PROFILE.toml --out OUT.dsn")
        make_dsn(a[0], load_profile(a[1]), stage, read_wiring(wiring), out)
        return 0
    if cmd == "run":
        cmd_run(a)
        return 0
    if cmd == "apply":
        out = opt(a, "--out")
        keep = flag(a, "--keep-copper")
        fill = flag(a, "--fill")
        if len(a) != 3:
            fail("input.invalid", "apply BOARD ROUTE.json PROFILE.toml")
        pj = profile_json(load_profile(a[2]))
        try:
            kicad("apply", a[0], a[1], pj, *(["--out", out] if out else []), *(["--keep"] if keep else []),
                  *(["--fill"] if fill else []))
        finally:
            os.remove(pj)
        return 0
    if cmd == "merge":
        if len(a) < 2:
            fail("input.invalid", "merge OUT.json ROUTE.json...")
        datas = [read_wiring(x) for x in a[1:]]
        m = ses.merge(*datas)
        digests = {d.get("placement_digest") for d in datas} - {None}
        if len(digests) > 1:
            fail("route.mixed", "the route files were routed against different placements")
        if digests:
            m["placement_digest"] = digests.pop()
        with open(a[0], "w") as fh:
            json.dump(m, fh, indent=1, sort_keys=True)
            fh.write("\n")
        return 0
    if cmd == "report":
        as_json = flag(a, "--json")
        if len(a) != 2:
            fail("input.invalid", "report ROUTE.json PROFILE.toml")
        data, p = read_wiring(a[0]), load_profile(a[1])
        r = lengths.check_groups(data, p)
        r["cuts"] = cuts.check(data, p)
        if as_json:
            print(json.dumps({"schema": "opendap.route-report/v1", **r}, indent=1, sort_keys=True))
        else:
            for g in r["groups"]:
                print("%-6s %-24s %3d nets  skew %s  %s" % (g["verdict"], g["group"], g["members"],
                                                            g.get("skew_mm", "-"), "; ".join(g["why"][:3])))
            print_cuts(r["cuts"])
        return 1 if any(g["verdict"] == "fail" for g in r["groups"]) or cut_failed(r["cuts"]) else 0
    fail("input.invalid", "unknown command %s (install, dsn, run, apply, merge, report)" % cmd)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
