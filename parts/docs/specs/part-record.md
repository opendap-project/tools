# Part record

- **Status:** draft
- **Schema:** [`opendap.part/v1`](../../../schemas/part.schema.json)
- **Tool:** `odw parts manifest check`, `odw parts manifest ids` and `odw parts manifest rekey` ([`record/`](../../record/)); shared pre-commit hook `part-record`

The part record lists every external file of the parts OpenDAP designs with: datasheets and manufacturer models. It is the libs repository's `parts/manifest.toml`. `odw parts sync` ([`sync.py`](../../sync.py)) reads it to fetch each file into the local cache, `~/.cache/opendap/parts/<manufacturer key>/<mpn>/` with the manufacturer key of the entry's id, and verify its sha256. Each entry has an id, so other records can cite a file without repeating its URL, revision and hash.

## Format

TOML. A top-level `schema` key, then one `[[file]]` table per external file:

```toml
schema = "opendap.part/v1"

[[file]]
id = "rockchip/rk3566/datasheet-3"
mpn = "RK3566"
manufacturer = "Rockchip"
kind = "datasheet"
url = "https://…"
revision = "Rev 1.1"
date = "2021-03-05"
sha256 = "…"
redistributable = false
```

| Field | Required | Meaning |
|---|---|---|
| `id` | yes | Stable identifier, unique in the manifest (see [Ids](#ids)) |
| `mpn` | yes | Manufacturer part number as printed, one per entry, or the series name for a file that covers a series |
| `manufacturer` | yes | The manufacturer's name |
| `kind` | yes | `datasheet`, `step`, `ibis`, `spice`, `touchstone`, `thermal` or `other` |
| `url` | yes | The official URL of the file; empty when no public file exists |
| `revision` | no | The document's revision as the manufacturer states it |
| `date` | no | The document's date, `YYYY`, `YYYY-MM` or `YYYY-MM-DD` |
| `sha256` | no | SHA-256 of the file as fetched from `url`; `odw parts sync` prints it for a file that has none |
| `redistributable` | yes | Whether the file's licence allows committing it; manufacturer files are not committed otherwise |

No other field is allowed. Notes about an entry go in TOML comments, which no tool reads.

## Ids

An id is `<manufacturer key>/<MPN key>/<kind>`, lower case and ASCII, with `[a-z0-9]` runs joined by single hyphens in its first two segments:

- the manufacturer key is the manufacturer's key in the libs repository, the same in every library, folder and record. The generator data `kicad/generator/{parts,bga}/<key>/*.toml` maps each `[part] manufacturer` display name to its folder (`ECS Inc.` is `ecs`). A library folder with no display name (lands, tails, footprints, symbols, 3D models) is the key of the manufacturer whose name derives to it once hyphens are ignored (`C&K` is `ck`). Only a manufacturer with no library takes its name in lower-case kebab case, in ASCII (`Würth Elektronik eiSos` becomes `wurth-elektronik-eisos`);
- the MPN key is the MPN in lower case, ASCII only, with each run of characters outside `a-z 0-9` replaced by one hyphen (`DF40C-30DS-DP-0.4V` becomes `df40c-30ds-dp-0-4v`, `MAX98357AETE+T` becomes `max98357aete-t`). The exact MPN stays in `mpn`, so the id loses nothing. An entry names one MPN; a file that covers a series is one entry whose `mpn` is the series name;
- a further file whose id is taken, by the same part and kind or by another MPN that folds to the same key, takes `-2`, `-3` and so on, in the order of the manifest.

The id is not derived from the sha256, because one file (a connector series catalogue, for example) can serve several MPNs.

Ids are permanent: assigned once, when the entry is added, and never recomputed. The check validates their format, presence and uniqueness only, so a manufacturer or an MPN corrected or renamed later moves no id and fails no check. When a manufacturer whose ids were derived later gets a library, the new library folder takes the key its ids already use.

`odw parts manifest ids` and `odw parts manifest rekey` take the libs checkout from `--libs DIR`, or else from the folder above the manifest's `parts/` folder when it holds `kicad/generator`. Without one, every key is derived from the name.

`odw parts manifest ids MANIFEST --write` gives an id to each entry that has none, and adds the `schema` key when it is missing. It changes no other line, keeps comments and order, and never changes an id already written. A new entry therefore takes the first free id, and an id stays valid after its entry's other fields are corrected. Without `--write` it prints the result; `--check` writes nothing and fails when an id is missing.

`odw parts manifest rekey MANIFEST` recomputes every id, for a change of the id rule while nothing outside libs cites the ids. Before it changes anything it searches the files tracked in every public repository of the workspace other than libs, and in each `--cited-in DIR` (a git checkout), for any id it would change, and refuses with `ids.cited` when one is cited. It lists every id that changes, writes them as JSON `{old: new}` with `--map FILE` for the records that follow, and rewrites only the id lines with `--write`.

## Check

`odw parts manifest check [MANIFEST...]` validates each manifest against the schema and fails on an id that two entries share, which the schema cannot see. It never recomputes an id. `--json` prints one `opendap.check-result/v1` document. With no file it reads `parts/manifest.toml` from the current folder, the libs repository root. The shared hook `part-record` (`parts/hooks/part-record.sh`) runs it when the manifest changes, in the tools uv project, because the schema check needs `jsonschema` (pinned in `uv.lock`), which a host Python may lack. Run by hand without it, the check stops with `tool.missing`.

Exit status: 0 valid, 1 invalid, 2 usage error or unreadable file.
