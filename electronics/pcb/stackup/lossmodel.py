"""odw stackup loss and conductor: conductor and dielectric loss of the [[class]] lines, and the width,
resistance and temperature rise of the [[conductor]] entries (supply and return copper).
Method: docs/specs/stackup-method.md, sections "Loss" and "Conductors"."""
from __future__ import annotations

import math

from stackmodel import Geometry, StackupError, _first_copper, _last_copper, copper, fs, impedance

RHO_CU = 1.7241e-8        # ohm m at 20 °C: annealed copper, 100 % IACS (IEC 60028)
MU0 = 4e-7 * math.pi      # H/m
NP_TO_DB = 20 / math.log(10)
LOSS_KEYS = {"frequencies_ghz", "tan_delta", "recede_um", "source"}
CONDUCTOR_KEYS = {"name", "layer", "current_a", "rise_c", "width_mm", "length_mm", "source", "notes"}
# IPC-2221B design equation I = k * dT^0.44 * A^0.725 (I in A, dT in °C, A in mil²); k for internal and
# external conductors.
IPC_K = {"internal": 0.024, "external": 0.048}


def _line(cls, r):
    """The per-line impedance and its inductance per metre: the odd mode of a pair, or the single line."""
    z = r.zodd if cls["type"] == "diff" else r.z0
    return z, z * math.sqrt(r.eps_eff) / fs.C0


def class_loss(doc, layers, cls):
    """Wheeler's incremental-inductance rule: R' = Rs (dL/dn) / mu0, with every conductor surface receded by
    `recede_um`; alpha_c = R' / (2 Z). Dielectric: alpha_d = pi f sqrt(eps_eff) tan_delta / c. Smooth copper."""
    cfg = doc.get("loss", {})
    unknown = set(cfg) - LOSS_KEYS
    if unknown:
        raise StackupError(f"[loss]: unknown keys {sorted(unknown)}")
    freqs = cfg.get("frequencies_ghz", [1.0])
    tans = cfg.get("tan_delta", [])
    d = float(cfg.get("recede_um", 1.0))
    w, gap = cls.get("width_um"), cls.get("gap_um")
    if w is None or (cls["type"] == "diff" and gap is None):
        raise StackupError(f"{cls['name']}: no geometry recorded")
    _, r1 = impedance(doc, layers, cls, Geometry(w, gap))
    _, r2 = impedance(doc, layers, cls, Geometry(w, gap, recede=d))
    z, l1 = _line(cls, r1)
    _, l2 = _line(cls, r2)
    dldn = (l2 - l1) / (d * 1e-6)
    rows = []
    for f_ghz in freqs:
        f = f_ghz * 1e9
        rs = math.sqrt(math.pi * f * MU0 * RHO_CU)
        r_per_m = rs * dldn / MU0
        alpha_c = r_per_m / (2 * z)
        unit = math.pi * f * math.sqrt(r1.eps_eff) / fs.C0
        rows.append({"frequency_ghz": f_ghz, "r_ohm_per_m": round(r_per_m, 1),
                     "conductor_db_per_100mm": round(NP_TO_DB * alpha_c * 0.1, 3),
                     "dielectric_db_per_100mm": [{"tan_delta": t, "db": round(NP_TO_DB * unit * t * 0.1, 3)}
                                                 for t in tans]})
    return {"name": cls["name"], "type": cls["type"], "width_um": w, "gap_um": gap,
            "z_line_ohm": round(z, 2), "eps_eff": round(r1.eps_eff, 3), "recede_um": d, "rows": rows}


def ipc2221_width_mm(current, t_um, rise, where):
    area = (current / (IPC_K[where] * rise ** 0.44)) ** (1 / 0.725)   # mil²
    return area / (t_um / 25.4) * 0.0254


def ipc2221_rise(current, width_mm, t_um, where):
    area = (width_mm / 0.0254) * (t_um / 25.4)
    return (current / (IPC_K[where] * area ** 0.725)) ** (1 / 0.44)


def conductor(doc, layers, c):
    unknown = set(c) - CONDUCTOR_KEYS
    if unknown:
        raise StackupError(f"conductor {c.get('name')}: unknown keys {sorted(unknown)}")
    for k in ("name", "layer", "current_a"):
        if k not in c:
            raise StackupError(f"conductor {c.get('name')}: {k} is required")
    i, L = copper(layers, c["layer"])
    if L.kind == "shield":
        raise StackupError(f"conductor {c['name']}: {L.name} is a shield, not a conductor layer")
    where = "external" if i in (_first_copper(layers), _last_copper(layers)) else "internal"
    t = L.base or L.t
    rise = float(c.get("rise_c", 10.0))
    need = ipc2221_width_mm(c["current_a"], t, rise, where)
    out = {"name": c["name"], "layer": L.name, "where": where, "copper_um": t, "current_a": c["current_a"],
           "rise_c": rise, "required_width_mm": round(need, 3), "source": c.get("source", "")}
    w = c.get("width_mm")
    if w is not None:
        out.update(width_mm=w, rise_at_width_c=round(ipc2221_rise(c["current_a"], w, t, where), 2), ok=w >= need)
        if "length_mm" in c:
            res = RHO_CU * c["length_mm"] * 1e-3 / (w * 1e-3 * t * 1e-6)
            out.update(length_mm=c["length_mm"], resistance_mohm=round(res * 1e3, 2),
                       drop_mv=round(res * c["current_a"] * 1e3, 1))
    else:
        out["ok"] = None
    return out
