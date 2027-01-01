"""odw pcb panel: draw the plan's panel with KiKit (run by panel.py in KiCad's Python, with KiKit on PYTHONPATH).

    build.py PLAN.json BOARD.kicad_pcb OUT.kicad_pcb
"""
import sys


def sections(p):
    c, mm = p["config"], lambda v: "%gmm" % v
    b, r, cu, f, t = c["boards"], c["rails"], c["cuts"], c["fiducials"], c["tooling"]
    return {
        "layout": {"type": "grid", "rows": str(b["rows"]), "cols": str(b["cols"]), "space": mm(b["space_mm"])},
        "tabs": {"type": "plugin", "code": "tabsplugin.PlanTabs", "arg": sys.argv[1]},
        "cuts": {"type": "mousebites", "drill": mm(cu["drill_mm"]), "spacing": mm(cu["spacing_mm"]),
                 "offset": mm(cu["offset_mm"]), "prolong": mm(cu.get("prolong_mm", 0.0))},
        "framing": {"type": {"lr": "railslr", "tb": "railstb"}[r["sides"]], "width": mm(r["width_mm"]),
                    "space": mm(b["space_mm"])},
        "fiducials": {"type": "3fid", "hoffset": mm(f["hoffset_mm"]), "voffset": mm(f["voffset_mm"]),
                      "coppersize": mm(f["copper_mm"]), "opening": mm(f["opening_mm"])},
        "tooling": {"type": "4hole", "hoffset": mm(t["hoffset_mm"]), "voffset": mm(t["voffset_mm"]),
                    "size": mm(t["diameter_mm"])},
        "post": {"millradius": mm(c.get("mill_radius_mm", 0.0))},
    }


def main():
    import json
    from kikit import panelize_ui_impl as ki
    from kikit.common import fakeKiCADGui
    from kikit.panelize_ui import doPanelization
    with open(sys.argv[1]) as fh:
        p = json.load(fh)
    fakeKiCADGui()
    preset = ki.obtainPreset([], **sections(p))
    doPanelization(sys.argv[2], sys.argv[3], preset)
    if p.get("coupons"):
        import coupons
        coupons.draw(sys.argv[3], p)


if __name__ == "__main__":
    main()
