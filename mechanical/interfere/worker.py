"""odw mech interfere's geometry, run by freecadcmd (FreeCAD 1.1): reads a job (the resolved spec as JSON), measures
every item pair whose bounding boxes meet (grown by the pair's clearance), writes what it measured as JSON.

    ODW_INTERFERE_JOB=job.json ODW_INTERFERE_OUT=out.json freecadcmd -c "exec(open('worker.py').read())"
"""
import ctypes
import json
import os
import sys

import Part
from FreeCAD import Vector


def cap_threads(n):
    """Size OpenCASCADE's default thread pool to n threads (0: OCC's default, one per logical core). FreeCAD runs
    every boolean in OCC's parallel mode and has no setting for it; the pool is OCC's own knob
    (OSD_ThreadPool::DefaultPool, Init), reached in the OCC library FreeCAD loaded. Returns whether it took."""
    if n <= 0:
        return True
    try:
        lib = ctypes.CDLL(os.path.join(os.path.dirname(Part.__file__), "libTKernel.dylib" if sys.platform == "darwin"
                                       else "libTKernel.so"))
        pool_of = getattr(lib, "_ZN14OSD_ThreadPool11DefaultPoolEi")
        init = getattr(lib, "_ZN14OSD_ThreadPool4InitEi")
    except (OSError, AttributeError):
        return False
    pool_of.restype, pool_of.argtypes = ctypes.c_void_p, [ctypes.c_int]
    init.restype, init.argtypes = None, [ctypes.c_void_p, ctypes.c_int]
    pool = ctypes.c_void_p.from_address(pool_of(n)).value     # the pool's handle holds its address first
    if not pool:
        return False
    init(pool, n)
    return True


def items(body):
    s = Part.Shape()
    s.read(body["step"])
    t = body["translate"]
    if any(t):
        s.translate(Vector(*t))
    if body["split"]:
        return list(s.Solids)
    return [s]


def bbox(shape):
    b = shape.BoundBox
    return [round(v, 4) for v in (b.XMin, b.YMin, b.ZMin, b.XMax, b.YMax, b.ZMax)]


def _meet(a, b, g):
    return all(a[i] - g <= b[i + 3] and b[i] - g <= a[i + 3] for i in range(3))


def candidate(sa, faces, bb, g):
    """Whether item box bb can meet shape sa within g: it meets the box of one of sa's faces, or it lies inside sa
    (its centre is). A hollow body's cavity holds many items that meet no face: they need no boolean."""
    if any(_meet(f, bb, g) for f in faces):
        return True
    c = Vector((bb[0] + bb[3]) / 2, (bb[1] + bb[4]) / 2, (bb[2] + bb[5]) / 2)
    return sa.isInside(c, 1e-6, True)


def measure(job):
    shapes = {n: items(b) for n, b in job["bodies"].items()}
    boxes = {n: [bbox(s) for s in v] for n, v in shapes.items()}
    out = []
    for p in job["pairs"]:
        g = p["clearance_mm"]
        for i, sa in enumerate(shapes[p["a"]]):
            faces = [bbox(f) for f in sa.Faces]
            for j, sb in enumerate(shapes[p["b"]]):
                ba, bb = boxes[p["a"]][i], boxes[p["b"]][j]
                if not _meet(ba, bb, g) or not candidate(sa, faces, bb, g):
                    continue
                try:
                    v = sa.common(sb).Volume
                except Exception:   # a boolean OCC refuses: reported as such, never as a pass
                    v = float("inf")
                d = None
                if g > 0 and v <= job["min_volume_mm3"]:
                    d = sa.distToShape(sb)[0]
                if v > job["min_volume_mm3"] or (d is not None and d < g):
                    out.append({"pair": "%s/%s" % (p["a"], p["b"]), "a": {"index": i, "bbox": ba},
                                "b": {"index": j, "bbox": bb}, "volume_mm3": v, "distance_mm": d})
    counts = {n: len(v) for n, v in shapes.items()}
    return {"measured": out, "items": counts}


with open(os.environ["ODW_INTERFERE_JOB"]) as fh:
    _job = json.load(fh)
_threads = int(_job.get("threads", 1))
_capped = cap_threads(_threads)
_res = measure(_job)
_res["threads"] = _threads if _capped else None
with open(os.environ["ODW_INTERFERE_OUT"], "w") as fh:
    json.dump(_res, fh)
