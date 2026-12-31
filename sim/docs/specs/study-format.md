# Simulation regression checks

A component's studies live in `studies/<domain>/<study>/` of its repository (the older `sim/<study>/` is still read until its last study moves). Each study that has pass/fail criteria lists them in its `checks.toml`, and `odw sim` runs them all after every design change: one table of results, one JSON report, exit status 1 when a check fails. Every limit names its source, so a failing check points at the constraint, ADR or requirement it protects.

## Running

```sh
odw sim list  [PATH] [--json]   # the checks and models, without running them (opendap.sim-checks/v1)
odw sim fetch [PATH] [--dry-run] # the declared models into the studies (never committed)
odw sim [run] [PATH] [--only 'output-stage/*'] [--json] [--report FILE] [--fetch] [--allow-missing-models] [--dry-run]
odw sim batch STUDY --cases FILE|- [--json] [--force] [--dry-run]   # a study's sweep (§ Batch)
```

`PATH` is a repository (its `studies/*/*/checks.toml` and `sim/*/checks.toml`), a folder of studies (one or two levels deep), or one study; the default is the current folder. `JOBS` sets how many checks run at once (default 2), `NGSPICE` the ngspice binary. The report goes to `<sim or studies folder>/results/regression.json` (`results/` is git-ignored in board repositories). `--dry-run` names the checks it would run, the report it would write and the models it would fetch, with where each comes from (the parts cache, or libs at the pinned tag), and does none of it. `list --json` adds `models`: each model's study, id, source, its tag and path (libs) or manufacturer, MPN and file (parts), and dest.

| Status | Meaning |
|---|---|
| `pass` | The value is within the limits |
| `fail` | The value is outside them |
| `error` | The run gave no value (simulation error, timeout, an unknown `.param`) |
| `blocked` | A model the check needs is missing; fails the run unless `--allow-missing-models` |

## `checks.toml`

```toml
version = 1

[[model]]                         # a vendor file a check needs
id = "tps62136"
manufacturer = "Texas Instruments"
mpn = "TPS62136"                  # its entry in libs parts/manifest.toml
file = "SLVMC09.zip"              # the file odw parts sync puts in the parts cache
member = "TPS62136_PSPICE_TRANS/TPS62136_TRANS.lib"   # inside the archive (optional)
dest = "models/TPS62136_TRANS.lib"                    # relative to the study
sha256 = "252dce79…"              # of dest

[[model]]                         # an open model from the libs release the component pins
id = "dcs-buck-generic"
source = "libs"                   # default "parts": the vendor file above
path = "spice/dcs-buck-generic.lib"   # in the libs release, relative
dest = "models/dcs-buck-generic.lib"  # relative to the study
sha256 = "…"                      # of dest

[[check]]
id = "inverter-peak-current"
description = "…"                 # optional
netlist = "tps65131-dc-load.cir"  # or: command = ["uv", "run", "run.py", "step903"]
params = { vin = 2.9 }            # netlist only: new values for existing .param entries
measure = "inv_pct"               # or: pattern = '^SUP=1 +\S+ +(\S+)'
reduce = "max"                    # first (default) | last | min | max | all
min = 0.0                         # at least one of min, max
max = 80.0
unit = "%"                        # optional
source = "BRD-049"                # required
models = ["tps62136"]             # optional
timeout = 600                     # optional, seconds (default 1800)
```

- **What runs.** A `netlist` is copied with its `params` applied and run as `ngspice -b` in the study folder, so `.spiceinit` and relative includes resolve. A `command` runs any program there (for example a study's own `run.py`). Identical runs (the same rendered netlist, or the same command, in the same study) execute once and their output is shared by every check that reads it, so a command never runs twice at the same time over the same result files.
- **What is measured.** `measure` reads the output lines `name = value` that ngspice prints for `.meas` and `print`. `pattern` is a regular expression whose first group is the value, for tables printed with `echo`. When a quantity appears several times, `reduce` picks one value, or `all` requires every value to be within the limits.
- **Limits** are in the unit ngspice prints (SI unless the netlist scales it); `unit` only labels the report.
- **Models** are declared, never committed: `odw sim fetch` (or `run --fetch`) places each in `dest`, checks its sha256 and refuses a `dest` that git does not ignore. A vendor model (`source = "parts"`, the default) comes from the parts cache: `odw parts sync --mpn` for the part, then `member` is extracted from the cached archive. A libs model (`source = "libs"`) comes from the libs release that the study's component pins under `[consumes]` in its `component.toml` (the nearest one at or above the study), read from the workspace's checkout at that tag or its `.state/pins/libs@<tag>`; `path` must stay inside that checkout. A study whose component pins no libs, a checkout off the tag or a file the release lacks fails the fetch. The sha256 is required for both: a libs release that changes the model fails its check until the study takes the new hash, so a model change is checked against the simulations that use it.

## Batch

`odw sim batch` runs the sweep a study's script would otherwise repeat: it renders a netlist template once per case and runs it, in parallel (`JOBS`), and the script reads the data files and computes its tables, calling the command rather than importing the tool. Cases are TOML or JSON (`-` reads JSON from stdin): `version = 1` and `[[case]]` entries with `name` (unique, `[A-Za-z0-9._-]+`), `netlist` and optional `params`. Each case is written to `results/<name>.cir` with its `params` applied to existing `.param` entries (an unknown name is an error), relative `.include` and `.lib` paths made absolute and the netlist's one `wrdata` target sent to `results/<name>.dat`; ngspice's output goes to `results/<name>.log`. After a run that exits 0 with data, `results/<name>.ok` records the sha256 of the rendering and of every file it includes; a case whose hash equals that record and whose data file exists is `cached` and does not run again (`--force` runs it). `results/` must be a folder of the study itself (a link, or one resolving elsewhere, is `results.unsafe`, exit 2), and no file in it is written through a link; one that exits non-zero, times out (`--timeout`, default 1800 s) or writes no data is `error`, and the exit status is 1. `--json` prints `opendap.sim-batch/v1`: the study, the ngspice version, counts per status and every case with its paths, exit code and run time.

## Study folder

A study answers one question with an evaluation matrix (RFC 0018). Its folder is `studies/<domain>/<study>/`, with `<domain>` one of `spice`, `si`, `pdn`, `power`, `thermal`, `acoustic`, `mechanical`, `layout`, `selection`. It holds its inputs (netlists, configuration, data), a `README.md` (the question, how to run it, what it establishes), its matrix in `opendap.matrix/v1` where it compares options (id, question, requirements, level, status, the tool that runs it, inputs, sources and decision are fields of the matrix), and its checks in `checks.toml` above. `results/` is generated and ignored, except `results/<variant>/*.json` that a verification row or a document cites as evidence, which is committed. Vendor models are fetched, never committed (`models/`).

## Report

`opendap.sim-report/v1`: `ok`, the ngspice version, the time, counts per status, and for every check its definition, `status`, `value` (and `values` for `reduce = "all"`), the run time in seconds and, when not passing, a `detail`.
