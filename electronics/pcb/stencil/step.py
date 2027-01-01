"""Step stencil keep-out: every aperture on a stepped part's side keeps a distance from the part's step pocket.

A stepped part (a step-down over fine-pitch parts) prints at the step's thickness inside a pocket. The pocket's edge
sits K from the part's outermost apertures (K1: step edge to the nearest aperture inside the step), and an aperture
outside the step keeps K from that edge too, so it keeps 2K from the part's apertures: `keepout` lists every other
aperture on the same side closer than 2K to a stepped part's aperture extent, as fail (under K: the pocket edge cannot
be placed between them) or warn (K to 2K: the edge fits, with less than K on the outer side; that outer figure is
taken as K, UNVERIFIED).

K defaults to 36 x the step depth: IPC-7525's step-stencil figure as secondary sources quote it (K1 0.36 mm for a
0.010 mm step, 0.90 mm for 0.025 mm); the standard's text was not read (UNVERIFIED), and other quotes of it give
more (1.08 mm). Give --keepout to use the house's figure.
"""


def default_keepout(t, step_t):
    """36 x the step depth, mm."""
    return round(36.0 * abs(t - step_t), 4)


def extent(rows):
    """The box around a part's apertures: (x0, y0, x1, y1)."""
    return (min(r["cx"] - r["hx"] for r in rows), min(r["cy"] - r["hy"] for r in rows),
            max(r["cx"] + r["hx"] for r in rows), max(r["cy"] + r["hy"] for r in rows))


def gap(box, r):
    """The distance between a box and an aperture's box, mm (0 when they overlap)."""
    dx = max(box[0] - (r["cx"] + r["hx"]), (r["cx"] - r["hx"]) - box[2], 0.0)
    dy = max(box[1] - (r["cy"] + r["hy"]), (r["cy"] - r["hy"]) - box[3], 0.0)
    return (dx * dx + dy * dy) ** 0.5


def keepout(rows, refs, k):
    """Each aperture closer than 2K to a stepped part's extent, on that part's side, not itself stepped."""
    out = []
    for ref in sorted(refs):
        own = [r for r in rows if r["ref"] == ref]
        if not own:
            raise ValueError(f"no paste aperture on {ref}")
        box = extent(own)
        for side in sorted({r["side"] for r in own}):
            for r in rows:
                if r["side"] != side or r["ref"] in refs:
                    continue
                g = gap(box, r)
                if g < 2 * k - 1e-9:
                    out.append({"stepped": ref, "near": r["ref"], "pad": r["pad"], "footprint": r["footprint"],
                                "gap": round(g, 4), "result": "fail" if g < k - 1e-9 else "warn"})
    return sorted(out, key=lambda e: (e["gap"], e["stepped"], e["near"], e["pad"]))
