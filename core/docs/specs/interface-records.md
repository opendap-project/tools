# Interface records

- **Status:** Implemented (2026-12-31). It implements the interface record of [RFC 0018](https://github.com/opendap-project/rfcs/blob/main/text/0018-digital-thread.md) §2 and §3: the generic schema, its profiles and their check.
- **Schema:** `opendap.interface/v1`, [`schemas/interface.schema.json`](../../../schemas/interface.schema.json); good and bad fixtures in [`schemas/tests/fixtures/schemas/interface/`](../../../schemas/tests/fixtures/schemas/interface/).
- **Tool:** `odw interface check` ([`core/bin/odw-interface`](../../bin/odw-interface), an entry point to [`core/odw/interfaces.py`](../../odw/interfaces.py)); the shared pre-commit hook `interface-records`.
- **Tests:** [`core/tests/test_interfaces.py`](../../tests/test_interfaces.py), fixture interface in [`core/tests/fixtures/interfaces/good/demo-v1/`](../../tests/fixtures/interfaces/good/demo-v1/).

## 1. The record

The component that owns an interface keeps one folder per interface, `interfaces/<id>/`, holding `interface.toml` and the files it names. The record states:

| Key | Required | Meaning |
|---|---|---|
| `schema` | yes | `opendap.interface/v1` |
| `id` | yes | The interface id, lowercase kebab-case; it is the folder's name |
| `name` | yes | Its name in prose |
| `owner` | yes | The owning component as repository and folder (`t1`, `hats/standard`) |
| `revision` | yes | `<major>` or `<major>.<minor>` ([RFC 0019](https://github.com/opendap-project/rfcs/blob/main/text/0019-versioning-and-releases.md) §4) |
| `status` | yes | `draft`, `accepted`, `frozen`, `superseded` or `withdrawn` |
| `spec` | yes | The specification that states its rules, from the owner's folder or as an https URL |
| `profile` | yes | The profiles that give its facts (§2), at least one |
| `carries` | no | Another owner's interface this one carries: its `interface`, `owner`, `revision` and `spec` URL |
| `implementation` | no | The components that implement it: `side`, `component`, optionally a connector `map` and a `doc` |

Unknown keys are rejected (RFC 0018 §3); a new key is added to the schema first.

## 2. Profiles

The facts of an interface (its contacts, its power, what each implementation declares) are data files, each described by a **profile**: a JSON Schema 2020-12 that the owner keeps beside the data and lists in the record (`[[profile]]`: `schema`, the profile's name `opendap.<kind>/vN`; `file`, its schema file; `base`; `data`, the files it describes). A profile refines one of two bases of `opendap.interface/v1`:

| `base` | Refines | Every document carries | Used for |
|---|---|---|---|
| `data` | `$defs/data` | `schema`, `interface`, `revision`, `status` | The interface's own facts, kept by the owner and listed under `data` |
| `declaration` | `$defs/declaration` | `schema` | What each implementation declares against the interface (a HAT's identity record), kept by the implementer; the record lists no data for it |

A profile:

1. is named after itself: its `title` starts `<schema>:` and `properties.schema.const` is the name;
2. refines its base: `allOf` holds `{"$ref": "https://github.com/opendap-project/tools/blob/main/schemas/interface.schema.json#/$defs/<base>"}`, and it may narrow the base's keys (a `const` interface, a revision pattern, fewer statuses);
3. closes itself with `"unevaluatedProperties": false`, so that a key neither the base nor the profile names is rejected.

The base is resolved from the schemas of the tools release that runs the check, by its `$id`; nothing is fetched (`odw.schemas.registry`).

## 3. The check

`odw interface check FOLDER... [--json]` reads each interface folder and reports every problem with a code:

| Code | Problem |
|---|---|
| `interface.not_found` | The folder holds no `interface.toml` |
| `interface.record.invalid`, `interface.record.schema` | The record does not parse, or is not valid `opendap.interface/v1`; a declaration profile lists data |
| `interface.record.id` | The record's `id` is not its folder's name |
| `interface.profile.missing`, `interface.profile.invalid` | A profile's file is absent, does not parse or is not valid JSON Schema 2020-12 |
| `interface.profile.name` | Its `title` or `properties.schema.const` does not name the profile |
| `interface.profile.base` | Its `allOf` does not refine the base the record declares |
| `interface.profile.open` | It does not close itself (`unevaluatedProperties` is not `false`) |
| `interface.data.missing`, `interface.data.invalid` | A data file is absent or does not parse |
| `interface.data.schema` | A data file is not valid against its profile, or names another schema |
| `interface.data.identity` | A data file's `interface` or `revision` is not the record's |

Exit status: 0 valid, 1 a problem found, 2 usage error. `--json` prints an `opendap.check-result/v1` document. The shared pre-commit hook `interface-records` runs the check on every folder that holds a changed file under `interfaces/`, in the tools' uv project (which pins `jsonschema`), from the tools release its consumer pins.
