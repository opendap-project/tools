"""Build the flex craft-check fixtures (§14, CRAFT-200 to CRAFT-212).

flex-good.kicad_pcb passes every flex check; flex-bad.kicad_pcb fails every one; flex-rigid.kicad_pcb
declares process = "rigid" while it draws a stiffener (CRAFT-200 fails). Run with KiCad's Python, then
commit the regenerated files:
  /Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3 \\
      pcb/craft/tests/fixtures/make_flex_fixture.py

Layout (mm): a 40 x 20 two-layer flex; an FR-4 stiffener on the back under the parts (x 2-12); a bend
zone BEND1 at x 20-26 with its bend line at x 23; a track crossing the bend.
"""

import json
import os
import sys

import pcbnew

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from make_fixture import Fixture, mm, pt  # noqa: E402

ROLES = {"User.11": "F.Stiffener.PI", "User.12": "B.Stiffener.PI", "User.13": "F.Stiffener.FR4",
         "User.14": "B.Stiffener.FR4", "User.15": "F.Stiffener.Steel", "User.16": "B.Stiffener.Steel",
         "User.17": "Bend.Lines", "User.18": "F.Shield", "User.19": "B.Shield"}
L = {k: getattr(pcbnew, k.replace(".", "_")) for k in ROLES}


class Flex(Fixture):
    def __init__(self, kind):
        Fixture.__init__(self, kind == "bad")
        pcbnew.KIID.SeedGenerator({"good": 11, "bad": 13, "rigid": 17}[kind])
        self.kind = kind
        ls = self.b.GetEnabledLayers()
        for k in ROLES:
            ls.AddLayer(L[k])
        self.b.SetEnabledLayers(ls)
        for k, name in ROLES.items():
            self.b.SetLayerName(L[k], name)

    def rect(self, x0, y0, x1, y1, layer, w=0.1, parent=None):
        s = pcbnew.PCB_SHAPE(parent or self.b)
        s.SetShape(pcbnew.SHAPE_T_RECT)
        s.SetStart(pt(x0, y0))
        s.SetEnd(pt(x1, y1))
        s.SetWidth(mm(w))
        s.SetLayer(layer)
        (parent or self.b).Add(s)

    def rule_area(self, name, x0, y0, x1, y1):
        z = pcbnew.ZONE(self.b)
        z.SetIsRuleArea(True)
        z.SetZoneName(name)
        z.SetLayerSet(pcbnew.LSET.AllCuMask())
        z.SetDoNotAllowVias(False)
        z.SetDoNotAllowTracks(False)
        z.SetDoNotAllowPads(False)
        z.SetDoNotAllowZoneFills(False)
        z.SetDoNotAllowFootprints(False)
        o = z.Outline()
        o.NewOutline()
        for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
            o.Append(mm(x), mm(y))
        self.b.Add(z)

    def build(self):
        bad, b = self.kind == "bad", self.b
        self.rect(0, 0, 40, 20, pcbnew.Edge_Cuts, 0.05)
        self.rect(2, 2, 12, 18, L["User.14"])
        self.text(4, 10, "FR4 t=0.2", L["User.14"], 0.8, 0.12)
        if self.kind == "rigid":
            return
        self.part("R1", 7, 6)
        self.part("R2", 7, 14 if not bad else 1.2)                      # CRAFT-203: off the stiffener
        self.rule_area("BEND1_R1.7_A180_S" if not bad else "BEND1_R0.5_A180_S", 20, 0, 26, 20)  # CRAFT-206
        self.line(23, 1, 23, 19, L["User.17"], 0.1)
        self.track([(14, 10), (32, 10)], 0.2, "SIG")
        self.track([(18, 11 if not bad else 10.1), (28, 11 if not bad else 10.1)], 0.2, "SIG4")  # CRAFT-211: stacked
        for t in list(b.GetTracks()):
            if t.GetNetname() == "SIG4":
                t.SetLayer(pcbnew.B_Cu)
        notes = "Fabrication notes: polyimide, adhesive build; coverlay yellow; stiffener FR-4; thickness 0.168 mm"
        if bad:
            notes = notes.replace("coverlay yellow; ", "")                 # CRAFT-212
            self.rule_area("BEND_X", 30, 0, 34, 20)                         # CRAFT-204: bad name
            self.line(37, 2, 37, 18, L["User.17"], 0.1)                     # CRAFT-204: line outside a zone
            self.line(14, 2, 16, 2, L["User.11"], 0.1)                      # CRAFT-202: open stiffener
            self.rect(13, 14, 19.5, 18, L["User.13"])                       # CRAFT-202 no t=; CRAFT-205 margin
            self.via(23, 4, 0.2, 0.4, "SIG")                                # CRAFT-205: via in the bend
            self.track([(15, 13), (23, 13)], 0.2, "SIG2")                   # CRAFT-205: width change
            self.track([(23, 13), (28, 13)], 0.3, "SIG2")
            self.track([(21, 16), (25, 20)], 0.2, "SIG3")                   # CRAFT-207: 45 deg crossing
            self.rect(30, 2, 34, 6, L["User.12"])                           # CRAFT-201: misnamed layer
            self.text(31, 4, "PI t=0.05", L["User.12"], 0.5, 0.08)
            b.SetLayerName(L["User.12"], "Stiffener")
        self.text(1, 22, notes, pcbnew.Cmts_User, 0.8, 0.12)
        ds = b.GetDesignSettings()
        ds.m_SolderMaskMinWidth = mm(0.1 if bad else 0.2032)                # CRAFT-208
        ds.m_SolderMaskExpansion = mm(0.05)

    def save_flex(self, name, cfg):
        path = os.path.join(HERE, name + ".kicad_pcb")
        pcbnew.SaveBoard(path, self.b)
        with open(os.path.join(HERE, name + ".craft.toml"), "w", encoding="utf-8") as fh:
            fh.write(cfg)
        project = {"meta": {"filename": name + ".kicad_pro", "version": 3},
                   "net_settings": {"classes": [{"name": "Default", "priority": 2147483647}], "meta": {"version": 4}}}
        with open(os.path.join(HERE, name + ".kicad_pro"), "w", encoding="utf-8") as fh:
            json.dump(project, fh, indent=2, sort_keys=True)
            fh.write("\n")
        print(path)


def main():
    cfgs = {"good": 'version = 1\ntarget = "Q2"\nprocess = "flex"\nthickness_mm = 0.168\ncoverlay_expansion_mm = 0.05\n',
            "bad": 'version = 1\ntarget = "Q2"\nprocess = "flex"\nthickness_mm = 0.168\n',
            "rigid": 'version = 1\ntarget = "Q1"\n'}
    for kind, cfg in cfgs.items():
        f = Flex(kind)
        f.build()
        f.save_flex("flex-" + kind, cfg)


if __name__ == "__main__":
    main()
