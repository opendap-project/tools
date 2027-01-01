"""What a libs checkout says about each part and land, for the assembly readiness check.

- `manifest`: the part record (parts/manifest.toml, opendap.part/v1): its files by MPN.
- `lifecycle`: lifecycle and second sources (PLIB-003) by MPN, and by each full ordering code a part lists in
  `orderable`, from the generator's part data (parts/, bga/) and the part records (records/).
- `series`: series records (kicad/generator/series/): a maker's series by its ordering-code prefixes (`codes`,
  each "<prefix>*"), with the series datasheet (a manifest file id) and lifecycle, for generic parts chosen by value
  that have no part record of their own. `series_of(line)` takes the longest prefix of the same manufacturer.
- `lands`: where each libs footprint's pads come from, by footprint name: the generator's part data and BGA data,
  its lands (lands/) and FPC tails (tails/), with the citation and whether the land data marks anything UNVERIFIED.

Python 3.11 (tomllib). Reads only; never writes the libs checkout.
"""
import glob
import os
import tomllib


def _load(path):
    with open(path, "rb") as fh:
        return tomllib.load(fh)


def _unverified(node, path, out):
    """Every string of the land data that says UNVERIFIED, as (where, text)."""
    if isinstance(node, dict):
        for k, v in node.items():
            _unverified(v, f"{path}.{k}" if path else k, out)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            _unverified(v, f"{path}[{i}]", out)
    elif isinstance(node, str) and "UNVERIFIED" in node:
        out.append((path, node))


def key(mpn):
    """How an MPN is matched: case and surrounding space ignored."""
    return mpn.strip().upper()


class Libs:
    def __init__(self, root):
        self.root = root
        self.gen = os.path.join(root, "kicad", "generator")
        self.manifest = self._manifest()
        self.files = {f["id"]: f for fs in self.manifest.values() for f in fs if f.get("id")}
        self.lifecycle, self.lands, self.series = {}, {}, []
        self.base = {}                                   # an orderable code's key -> its part record's mpn
        self._index()

    def _manifest(self):
        out = {}
        path = os.path.join(self.root, "parts", "manifest.toml")
        if os.path.isfile(path):
            for f in _load(path).get("file", []):
                out.setdefault(key(f["mpn"]), []).append(f)
        return out

    def _files(self, sub):
        base = os.path.join(self.gen, sub)
        return sorted(p for p in glob.glob(os.path.join(base, "**", "*.toml"), recursive=True)
                      if "pins" not in os.path.relpath(p, base).split(os.sep)[:-1])

    def _rel(self, path):
        return os.path.relpath(path, self.root)

    def _index(self):
        for sub in ("parts", "bga", "records"):
            for path in self._files(sub):
                data = _load(path)
                part = data.get("part")
                if not part or "mpn" not in part:
                    continue
                rec = {"lifecycle": part.get("lifecycle"), "second_sources": part.get("second_sources"),
                       "datasheet_rev": part.get("datasheet_rev"), "file": self._rel(path)}
                for code in [part["mpn"]] + list(part.get("orderable") or []):   # exact codes only
                    self.lifecycle[key(code)] = rec
                    self.base[key(code)] = part["mpn"]
                fp = data.get("footprint")
                if fp and fp.get("name") and sub != "records":
                    self._land(fp, data, path)
        for path in self._files("series"):
            s = _load(path).get("series") or {}
            for code in s.get("codes") or []:
                if isinstance(code, str) and code.endswith("*") and len(code) > 1:
                    self.series.append((key(code[:-1]), code, dict(s, file=self._rel(path))))
        for sub in ("lands", "tails"):
            for path in self._files(sub):
                data = _load(path)
                fp = data.get("footprint") or data.get("tail") or {}
                name = fp.get("name") or os.path.splitext(os.path.basename(path))[0]
                self._land(dict(fp, name=name), data, path)

    def _land(self, fp, data, path):
        cite = (fp.get("land_pattern_cite") or (data.get("land") or {}).get("datasheet")
                or (data.get("package") or {}).get("cite") or (data.get("part") or {}).get("datasheet_rev") or "")
        marks = []
        _unverified({"footprint": fp, "land": data.get("land"), "package": data.get("package")}, "", marks)
        self.lands.setdefault(fp["name"], {
            "kind": fp.get("land_pattern") or ("bga" if os.path.relpath(path, self.gen).startswith("bga") else "drawing"),
            "cite": cite, "unverified": marks, "file": self._rel(path)})

    def series_of(self, line):
        """(pattern, series record) whose code prefix starts the line's MPN, of the line's manufacturer; the longest
        prefix wins. None when no series claims the MPN."""
        mpn = key(line.get("mpn") or "")
        makers = {key(p.get("manufacturer") or "") for p in line.get("parts", [])}
        hits = [(len(pre), code, rec) for pre, code, rec in self.series
                if mpn.startswith(pre) and key(rec.get("manufacturer") or "") in makers]
        if not mpn or not hits:
            return None
        _, code, rec = max(hits, key=lambda h: h[0])
        return code, rec

    def footprint_dir(self, lib):
        """The folder of a libs footprint library (kicad/footprints/<lib>.pretty), or None."""
        d = os.path.join(self.root, "kicad", "footprints", lib + ".pretty")
        return d if os.path.isdir(d) else None
