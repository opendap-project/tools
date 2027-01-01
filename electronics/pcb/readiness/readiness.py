"""odw pcb readiness: is a board ready for turn-key assembly? An evaluation matrix (opendap.matrix/v1) with one
option per BOM line and one criterion per check: orderable MPN, lifecycle, datasheet, land source, 3D model, CPL
convention; with --package, the fab package's pick-and-place and BOM against the board; with --house (and --facts), the
prototype assembly checks: machine placement, soldering process, packaging, MSL, reflow and mass on the hanging side.

Spec: electronics/docs/specs/assembly-readiness.md. Python 3.11; no KiCad needed (the package comes from odw pcb fab).
"""
import csv
import io
import json
import os
import re
import sys
import tomllib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "core"))
import assembly  # noqa: E402
import checks  # noqa: E402
import clihost  # noqa: E402
import kicadfp  # noqa: E402
from libsidx import Libs, key  # noqa: E402
from package import Package  # noqa: E402

TOOL = "odw pcb readiness"
clikit = clihost.load(TOOL)
from odw import evaluate  # noqa: E402

LANDS_SCHEMA = "opendap.land-checks/v1"
CRITERIA = [("mpn", "Orderable part: Manufacturer and MPN"), ("lifecycle", "Lifecycle in the part record"),
            ("datasheet", "Datasheet in the part record"), ("land", "Land from a cited drawing"),
            ("model", "3D model"), ("cpl", "CPL origin and zero orientation")]
PACKAGE = [("pos", "Package pick-and-place matches the board"), ("bom", "Package BOM matches the board")]
HOUSE = [("placeable", "Machine placement at the house"), ("process", "Soldering process"), ("packaging", "Packaging the house feeds"),
         ("msl", "Moisture sensitivity"), ("reflow", "Reflow profile and passes"), ("second_side", "Mass on the hanging side")]


def _toml(path, schema, what):
    data = clikit.load_toml(path, "input.invalid")
    if data.get("schema") != schema:
        raise clikit.CliError("input.invalid", f"{path}: schema is {data.get('schema')!r}, not {schema}",
                              f"{what} starts with schema = \"{schema}\"", f"$EDITOR {path}", 2)
    return data


def bom_lines(parts, line_map):
    """The board's BOM lines: parts in the BOM grouped as the fab BOM groups them (Value, Footprint, MPN)."""
    groups = {}
    for p in parts:
        if {"exclude_from_bom", "dnp", "board_only"} & p["attrs"]:
            continue
        groups.setdefault((p["value"], f"{p['lib']}:{p['name']}", p["mpn"]), []).append(p)
    lines = []
    for (value, fpid, mpn), ps in groups.items():
        ps.sort(key=lambda p: [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", p["ref"])])
        n = line_map.get(key(mpn)) if mpn else None
        lib, _, name = fpid.partition(":")
        label = f"L{n} " if n is not None else ""
        lines.append({"id": json.dumps([value, fpid, mpn], ensure_ascii=False), "name": f"{label}{mpn or value} · {name} · {len(ps)}× ({ps[0]['ref']}…)",
                      "line": n, "mpn": mpn, "value": value, "fpid": fpid, "lib": lib, "fp": name, "parts": ps})
    lines.sort(key=lambda l: (l["line"] is None, l["line"] or 0, l["parts"][0]["ref"]))
    return lines


class Context:
    def __init__(self, board, libs_dir, lands, package, cache, house=None, facts=(), substrate="rigid", hanging="B",
                 envelopes=None, density=assembly.DENSITY_MAX_G_CM3):
        self.house, self.facts, self.substrate, self.hanging = house, list(facts), substrate, hanging
        self.envelopes, self.density = envelopes, density
        self.board, self.dir = board, os.path.dirname(os.path.abspath(board))
        self.env = {"KIPRJMOD": self.dir, "ODAP_LIBS_DIR": libs_dir,
                    "OPENDAP_KICAD_3DMODELS": os.path.join(libs_dir, "kicad", "3dmodels")}
        self.libs, self.lands, self.package = Libs(libs_dir), lands, package
        self.table = kicadfp.lib_table(os.path.join(self.dir, "fp-lib-table"))
        self.cache = self._cache if cache else None
        self._geo = {}

    def resolve(self, path):
        return kicadfp.expand(path, self.env)

    def geometry(self, line):
        if line["fpid"] not in self._geo:
            uri = self.table.get(line["lib"])
            d = self.resolve(uri) if uri else self.libs.footprint_dir(line["lib"])
            f = os.path.join(d, line["fp"] + ".kicad_mod") if d else None
            geo = None
            if f and os.path.isfile(f):
                with open(f, encoding="utf-8") as fh:
                    geo = kicadfp.footprint_geometry(fh.read())
            self._geo[line["fpid"]] = geo
        return self._geo[line["fpid"]]

    def _cache(self, f):
        from odw import fetch
        name = os.path.basename(f["url"].split("?")[0]) or f"{f['kind']}.bin"
        head = str(f.get("id", "")).split("/")[0]
        k = head if fetch.KEY.fullmatch(head) else fetch.maker_key(f["manufacturer"])
        path = fetch.cache_root("parts") / k / fetch.slug(f["mpn"]) / name
        if not path.is_file():
            return "missing"
        import hashlib
        return "cached" if hashlib.sha256(path.read_bytes()).hexdigest() == f["sha256"] else "with another sha256"


def study(ctx, lines):
    in_libs = {l for l, uri in ctx.table.items() if uri and "${ODAP_LIBS_DIR}" in uri} or None
    for l in lines:
        l["lib_in_libs"] = (l["lib"] in in_libs) if in_libs is not None else ctx.libs.footprint_dir(l["lib"]) is not None
    fn = {
        "mpn": lambda o: checks.mpn(_line(o)),
        "lifecycle": lambda o: checks.lifecycle(_line(o), ctx.libs),
        "datasheet": lambda o: checks.datasheet(_line(o), ctx.libs, ctx.cache),
        "land": lambda o: checks.land(_line(o), ctx.libs, ctx.lands),
        "model": lambda o: checks.model(_line(o), ctx.resolve),
        "cpl": lambda o: checks.cpl(_line(o), ctx.geometry),
    }
    crit = [{"id": i, "title": t, "kind": "hard", "evaluate": fn[i]} for i, t in CRITERIA]
    if ctx.package:
        crit += [{"id": "pos", "title": PACKAGE[0][1], "kind": "hard", "evaluate": lambda o: ctx.package.cpl(_line(o))},
                 {"id": "bom", "title": PACKAGE[1][1], "kind": "hard", "evaluate": lambda o: ctx.package.bom_row(_line(o))}]
    if ctx.house:
        h, g = ctx.house, ctx.geometry
        sides = sorted({p["side"] for l in lines for p in l["parts"]})

        def fx(o):
            return assembly.facts_for(_line(o), ctx.facts)
        hfn = {
            "placeable": lambda o: assembly.placeable(_line(o), g(_line(o)), h, ctx.substrate),
            "process": lambda o: assembly.process(_line(o), fx(o), h),
            "packaging": lambda o: assembly.packaging(_line(o), fx(o), h),
            "msl": lambda o: assembly.msl(_line(o), fx(o), h),
            "reflow": lambda o: assembly.reflow(_line(o), fx(o), h, len(sides)),
            "second_side": lambda o: assembly.second_side(_line(o), g(_line(o)), fx(o), h, ctx.hanging, sides,
                                                          ctx.envelopes, ctx.density),
        }
        crit += [{"id": i, "title": t, "kind": "hard", "evaluate": hfn[i]} for i, t in HOUSE]
    options = [{"id": l["id"], "name": l["name"], "_line": l} for l in lines]
    s = evaluate.Study(f"assembly-readiness:{os.path.basename(ctx.board)}", f"Assembly readiness of {os.path.basename(ctx.board)}",
                       options, crit, aggregation="worst-state", recommend=False)
    m = s.run()
    if ctx.house:
        m["reflow_window"] = assembly.profile_window(lines, ctx.facts, ctx.house)
    for o in m["options"]:
        l = o.pop("_line")
        o.update({"line": l["line"], "mpn": l["mpn"], "value": l["value"], "footprint": l["fpid"],
                  "refs": [p["ref"] for p in l["parts"]]})
    return m


def load_envelopes(path):
    """{ref: {box, height, side}} from a board's export facts (opendap.board-facts/v1)."""
    try:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
    except (OSError, ValueError) as e:
        raise clikit.CliError("input.invalid", f"{path}: {e}", "give the board's export facts JSON", f"ls {path}", 2)
    if d.get("schema") != "opendap.board-facts/v1":
        raise clikit.CliError("input.invalid", f"{path}: schema is not opendap.board-facts/v1",
                              "the envelopes come from the component export's board facts", f"head {path}", 2)
    return {p["ref"]: {"box": p["box"], "height": p["height"], "side": p["side"]} for p in d.get("parts", [])
            if p.get("box") and p.get("height") is not None}


def _line(option):
    return option["_line"]


def render(m, extra):
    md = evaluate.render_markdown(m).replace("odw evaluate", TOOL)
    counts = {}
    for r in m["results"]:
        counts.setdefault(r["criterion"], {}).setdefault(r["state"], 0)
        counts[r["criterion"]][r["state"]] += 1
    head = ["", "## Summary", "", "| Check | " + " | ".join(evaluate.STATE_SCORE) + " |", "|---|" + "---|" * len(evaluate.STATE_SCORE)]
    head += [f"| {c['id']} | " + " | ".join(str(counts.get(c["id"], {}).get(s, 0)) for s in evaluate.STATE_SCORE) + " |" for c in m["criteria"]]
    if extra:
        head += ["", f"Package references the board does not place: {', '.join(extra['pos']) or 'none'}; "
                 f"not listed on the board: {', '.join(extra['bom']) or 'none'}."]
    w = m.get("reflow_window")
    if w:
        verdict = "open" if w["open"] else "CLOSED: no profile serves every part"
        head += ["", f"Reflow profile window: peak {w['min_c']} °C (lowest lead-free peak) to {w['max_c']} °C (set by "
                 f"{w['set_by']}, the lowest stated maximum): {verdict}."]
    title_end = md.index("\n\n", md.index("# ")) + 1
    out = md[:title_end] + "\n".join(head) + "\n" + md[title_end:]
    # Reasons quote datasheet URLs: autolinks keep the page valid Markdown (MD034), and no line keeps trailing spaces.
    out = re.sub(r"(?<![<(])\b(https?://[^\s<>()\]]+[^\s<>()\].,;:])", r"<\1>", out)
    out = re.sub(r"(?<![/<(`.\w])(www\.[^\s<>()\]`]+[^\s<>()\]`.,;:])", r"`\1`", out)  # a scheme-less address: code
    return "\n".join(line.rstrip() for line in out.split("\n"))


def long_csv(m):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["line", "mpn", "footprint", "refs", "check", "result", "reason"])
    opt = {o["id"]: o for o in m["options"]}
    for r in m["results"]:
        o = opt[r["option"]]
        w.writerow([o["line"] if o["line"] is not None else "", o["mpn"] or o["value"], o["footprint"],
                    " ".join(o["refs"]), r["criterion"], r["state"], r["why"]])
    return buf.getvalue()


def body(argv):
    p = clikit.Parser(prog=TOOL, summary="Check a board's BOM lines for turn-key assembly: an evaluation matrix",
                      examples=[f"{TOOL} hardware/main-board/board.kicad_pcb --libs $ODAP_LIBS_DIR --out /tmp/ready",
                                f"{TOOL} board.kicad_pcb --lines bom/lines.toml --lands land-checks.toml --package fab/ --json"])
    p.add_argument("board", help="the .kicad_pcb")
    p.add_argument("--libs", default=os.environ.get("ODAP_LIBS_DIR"), help="libs checkout (default: $ODAP_LIBS_DIR)")
    p.add_argument("--lines", help="the BOM lines: a TOML file of [[line]] tables with line and mpns, to label each row")
    p.add_argument("--lands", help=f"the board's land checks ({LANDS_SCHEMA}) for footprints libs does not generate")
    p.add_argument("--package", help="a fab package folder from odw pcb fab (<name>-pos.csv, <name>-bom.csv)")
    p.add_argument("--house", help=f"an assembly house's published capabilities ({assembly.HOUSE_SCHEMA}): adds the prototype assembly checks")
    p.add_argument("--facts", help=f"the parts' assembly facts from their datasheets ({assembly.FACTS_SCHEMA})")
    p.add_argument("--substrate", choices=("rigid", "flex"), default="rigid", help="the board's substrate, for the house's limits (default rigid)")
    p.add_argument("--hanging-side", choices=("F", "B"), default="B", help="the side reflowed first, which hangs in the second pass (default B)")
    p.add_argument("--envelopes", help="the board's export facts (opendap.board-facts/v1: each part's box and height): bound a "
                   "hanging part's mass with no published mass by its envelope and --density-max")
    p.add_argument("--model-heights", action="store_true",
                   help="take each part's height from its 3D model (heights.py) where --envelopes gives none")
    p.add_argument("--density-max", type=float, default=assembly.DENSITY_MAX_G_CM3,
                   help=f"g/cm³ for that bound (default {assembly.DENSITY_MAX_G_CM3}, copper)")
    p.add_argument("--cache", action="store_true", help="also verify each datasheet in the local parts cache")
    p.add_argument("--out", help="write <board>-readiness.md, .csv and .json here")
    p.add_argument("--json", action="store_true", help="print the matrix as JSON")
    a = p.parse_args(argv)
    if not a.libs or not os.path.isdir(a.libs):
        raise clikit.CliError("libs.not_found", f"no libs checkout: {a.libs!r}", "the board's footprints and part data come from libs",
                              f"{TOOL} {a.board} --libs <libs checkout>", 2)
    if not os.path.isfile(a.board):
        raise clikit.CliError("input.invalid", f"no board file {a.board}", "give the .kicad_pcb", f"ls {a.board}", 2)
    line_map = {}
    if a.lines:
        for l in clikit.load_toml(a.lines, "input.invalid").get("line", []):
            if "line" not in l:
                raise clikit.CliError("input.invalid", f"{a.lines}: a [[line]] without line", "each [[line]] has line and mpns",
                                      f"$EDITOR {a.lines}", 2)
            for mpn in l.get("mpns", []):
                line_map.setdefault(key(mpn), l["line"])
    lands = _toml(a.lands, LANDS_SCHEMA, "a land check file").get("land", []) if a.lands else []
    package = Package(a.package) if a.package else None
    house = _toml(a.house, assembly.HOUSE_SCHEMA, "an assembly house file") if a.house else None
    facts = _toml(a.facts, assembly.FACTS_SCHEMA, "an assembly facts file").get("part", []) if a.facts else []
    if a.facts and not house:
        raise clikit.CliError("input.invalid", "--facts without --house", "the facts are graded against a house's capabilities",
                              f"{TOOL} {a.board} --house <house.toml> --facts {a.facts}", 2)
    envelopes = load_envelopes(a.envelopes) if a.envelopes else None
    if a.model_heights:
        import heights
        env = {"KIPRJMOD": os.path.dirname(os.path.abspath(a.board)), "ODAP_LIBS_DIR": os.path.abspath(a.libs),
               "OPENDAP_KICAD_3DMODELS": os.path.join(os.path.abspath(a.libs), "kicad", "3dmodels")}
        modelled = heights.model_heights(a.board, lambda path: kicadfp.expand(path, env))
        envelopes = {**{r: dict(e, box=None) for r, e in modelled.items()}, **(envelopes or {})}
    ctx = Context(a.board, os.path.abspath(a.libs), lands, package, a.cache, house, facts, a.substrate, a.hanging_side,
                  envelopes, a.density_max)
    parts = kicadfp.board_footprints(a.board)
    m = study(ctx, bom_lines(parts, line_map))
    extra = None
    if package:
        pos_refs = {p["ref"] for p in parts if not {"exclude_from_pos_files", "dnp"} & p["attrs"]}
        bom_refs = {p["ref"] for p in parts if not {"exclude_from_bom", "dnp", "board_only"} & p["attrs"]}
        x_pos, x_bom = package.extra(pos_refs, bom_refs)
        extra = m["package_extra"] = {"pos": x_pos, "bom": x_bom}
    md = render(m, extra)
    if a.out:
        os.makedirs(a.out, exist_ok=True)
        stem = os.path.join(a.out, os.path.splitext(os.path.basename(a.board))[0] + "-readiness")
        for ext, text in ((".md", md), (".csv", long_csv(m)), (".json", json.dumps(m, indent=1, ensure_ascii=False) + "\n")):
            with open(stem + ext, "w", encoding="utf-8") as fh:
                fh.write(text)
    if a.json:
        print(json.dumps(m, ensure_ascii=False))
    elif not a.out:
        sys.stdout.write(md)
    fails = any(v["verdict"] == "fail" for v in m["verdicts"]) or bool(extra and (extra["pos"] or extra["bom"]))
    fails = fails or bool(m.get("reflow_window") and not m["reflow_window"]["open"])
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(clikit.main(TOOL, body))
