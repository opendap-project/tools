# Rename

- **Status:** draft
- **Tool:** `odw rename` (`workspace/odw/rename.py`, `workspace/odw/rename_map.py`, `workspace/odw/rename_rewrite.py`, `workspace/odw/rename_keys.py`, `workspace/odw/rename_generated.py`, `workspace/odw/rename_merge.py`, `workspace/odw/rename_merge_git.py`, `workspace/odw/rename_config.py`, `workspace/odw/rename_precommit.py`, `workspace/odw/rename_links.py`); schemas [`schemas/rename-plan.schema.json`](../../../schemas/rename-plan.schema.json), [`schemas/rename-merge.schema.json`](../../../schemas/rename-merge.schema.json) and [`schemas/rename-config.schema.json`](../../../schemas/rename-config.schema.json)
- **Applies:** [RFC 0017](https://github.com/opendap-project/rfcs/blob/main/text/0017-naming-and-topology.md) §7, steps 2 to 4 (merge with history, apply the rename map, rewrite links, render the shared configuration), one root at a time

The topology cutover moves each root's source repositories into one repository and renames what the rename map lists. `odw rename merge` builds the root repository from its sources with their history; `odw rename` then applies the mechanical part of the map to it: it moves files with `git mv`, rewrites relative Markdown links, GitHub URLs and identifiers, and reports what is left. It never touches another root or repository and never pushes.

```sh
odw rename merge libs --map rename-map.tsv --into ../libs --dry-run   # sources, heads, steps
odw rename merge libs --map rename-map.tsv --into ../libs            # the new root, with history
odw rename plan libs --map rename-map.tsv            # dry run: every move and rewrite
odw rename plan libs --map rename-map.tsv --json     # the same as opendap.rename-plan/v1
odw rename plan libs --map rename-map.tsv --kind mfr # only the maker-key rows
odw rename apply libs --map rename-map.tsv --root-dir ../libs
odw rename check libs --map rename-map.tsv --root-dir ../libs --json
odw rename apply tools --map rename-map.tsv --root-dir ../tools --structure-only   # each source whole in its folder
odw rename config libs --map rename-map.tsv --root-dir ../libs --dry-run           # the shared configuration
```

## The rename map

A TSV file with a header row. Columns: `old`, `new`, `kind`, `action` (required), `notes`, `scope`, and an optional `root`. The tool reads three kinds of row:

| Row | `old` | `new` | Used for |
| --- | --- | --- | --- |
| Repository | `repo:opendap-project/<name>` | `repo:opendap-project/<root> (<folder>/)` | Which root a source repository joins, and the folder its files land in |
| Path | A workspace path (`public/libs/kicad/README.md`), or a folder pattern ending in `/**` | `<root>/<path>`; several targets separated by `;`; empty for a delete | Moves, deletes, and the rows left to other tools |
| Identifier | `<kind>:<value>` (`env:ODAP_X`, `crate:odap-y`, `identifier:<sub>:<value>`); several values separated by `;`; a path the text names without its scheme carries it as a qualifier (`path:fw_cfg:opt/org.opendap/x` matches `opt/org.opendap/x`) | the same kind with the new values; a value written without the kind takes the old one's | Identifier rewrites |

A repository's landing folder is the single folder its repository row names (`(kicad/)`, `(folder board/)`, `env/`). When the row names none or several, the landing is unknown and the repository's path rows stay pending; `--landing <name>=<folder>` sets it.

**After a structure-only cut.** A source that left `repos.tsv` at its root's cut is found again (HL-71): its old workspace path from the manifest's git history (the row the cut removed, `public/toolkit/host`), and its landing from the root's merge commit (`- toolkit-host → host/: …`), which wins over the folder its repository row names. So `plan` and `apply` move the root's content by the map's rows after the cut, as `tools` does with its domain folders. The plan lists as `uncovered` every tracked file of the root that no path row accounts for, by its old path inside the root or its new one; a root file that stays has a `keep` row from `public/<root>/<path>` to itself. A content move is complete when `uncovered` is empty.

## Verbs

| Verb | Does | Exit status |
| --- | --- | --- |
| `merge ROOT --into DIR` | Builds the root repository from its sources with their history (below). `--dry-run` lists the sources, their heads and the steps instead | 0 merged; 1 refused or a check failed; 2 on usage |
| `plan ROOT` | Lists every move, delete, identifier rewrite and link or URL rewrite the root needs. Changes nothing | 0; 2 on usage |
| `apply ROOT` | Performs the plan in the root checkout and commits it locally: two commits by default, one with `--one-commit`, none with `--no-commit`. `--dry-run` prints the plan instead | 0 applied; 1 refused; 2 on usage |
| `check ROOT` | The naming lint: old paths and old references left, and generated files not rendered from their source, as `opendap.check-result/v1` | 0 nothing old left; 1 old names left; 2 on usage |
| `config ROOT` | Renders the root's shared configuration (below) in one local commit. `--dry-run` lists what it does instead | 0 done or nothing to do; 1 refused; 2 on usage |

**What the tool reads.** When the root checkout (`--root-dir`, default `<workspace>/public/<root>`) is a git repository, the tool reads its tracked files (`view: root`). Before the history merge it reads each source repository's tracked files under its landing folder instead (`view: sources`), so a cut can be planned before it starts. `apply` needs the root checkout.

**Which rows apply.** Rows whose source or target is in the root. Per path row:

| Action | Result |
| --- | --- |
| `move`, `rename`, `keep` with one target in the same root | A move (nothing when the path does not change). A `dir/**` row moves every file below `dir` |
| `delete` | A delete |
| A target in another root | `cross_root` (`out` or `in`): moved at the later root's cut, never by this one |
| `merge`, `convert`, `split`, `extract`, `generate`, `archive`, or several targets | `pending`: done by the tool that renders, converts or generates the file, or by hand |

A move whose source is gone and whose target exists is `done`; one whose source and target are both gone is `missing` (a stale row). Two rows moving files to one path, or a target that exists and stays (compared without case, for case-insensitive file systems), is a `conflict`; so is a merge clash, two files that end at one path through maker keys (`Rockchip.kicad_sym` and `Rockchip_PMIC.kicad_sym` both becoming `rockchip.kicad_sym`), whose reason names both files.

**`--structure-only`** cuts the root as structure only: each source keeps its paths under its landing folder, so no path row moves or deletes anything and no identifier row applies. Rows into or out of other roots are still listed as `cross_root`; URLs and links still follow the landings (`toolkit-hooks/blob/main/README.md` → `tools/blob/main/hooks/README.md`, then a relative link inside the root). The plan says `structure_only: true`. A root cut this way (tools, 2026-10-27) does its content moves as tasks inside the root afterwards.

**`--kind K[,K]`** limits the identifier rows to those kinds (`mfr`, `env`, `crate`, …), so one kind can land on its own; path rows, links and URLs apply as without it.

## Rewrites

Every text file of the root (UTF-8, no NUL byte, at most 8 MiB) is read once. Files that are deleted are skipped, and so is test data: everything under a `fixtures/`, `golden/` or `snapshots/` folder (a fixture compared byte for byte by a sha256 golden). Under a `tests/` folder URLs and links are test data and stay, but identifier rows apply, since a test drives the renamed binary, crate or path (`tests/e2e/`, a soak script; HL-109). An ADR whose status is accepted, superseded, deprecated or rejected is never rewritten: a later ADR supersedes it, never an edit.

1. **GitHub URLs** `https://github.com/opendap-project/<repo>[/(blob|tree|raw)/<ref>/<path>]` to a source repository of a root already cut become URLs of that root: `kicad-lib/blob/main/README.md` → `libs/blob/main/kicad/README.md`; a bare repository URL points to its folder (`libs/tree/main/kicad`), and `<repo>.git` to `<root>.git`. Only refs `main`, `master` and `HEAD` move: a tag or commit keeps pointing to the archived repository, which still serves it. The bare issue tracker `<repo>/issues` becomes `<root>/issues`, since an archived repository takes no issues; one issue (`issues/7`), pull requests and other repository pages stay. The sources of a root cut earlier are known from their repository rows even after `repos.tsv` dropped them (`kicad-lib` after the libs cut), so their URLs follow that root's map rows too; when that root's checkout is in the workspace (`public/<root>`), each source lands where that root's merge commit recorded it (`- toolkit-host → host/: …`), not where the map planned, and a row whose source file is still there and whose target is not has not landed (the root was cut as structure only) and is not followed. Three line contexts differ: a pre-commit `repo:` pin (`.pre-commit-config.yaml`) stays, because its `rev` is a tag of the old repository and the pin moves with it after the cut; a Cargo git pin (`git =` in `Cargo.toml`, `source = "git+…"` in `Cargo.lock`) stays for the same reason; and a repository URL in package metadata (`repository =`, `homepage =`, `documentation =`, `Source =`) becomes the root's own URL, never `<root>/tree/main/<folder>`. A root that reuses a source's name (`t1`, whose source `t1` lands in `product/`) leaves its URLs under one of its landing folders as they are (`t1/blob/main/board/…` is already new), and so does its bare URL, which is the root's own (`t1`, never `t1/tree/main/product`); so the rewrite is idempotent and `check` passes after `apply`.
2. **Relative Markdown links** (`[text](target)` and reference definitions) are recomputed for files that move and for targets that move, anchors kept. A folder target follows its files when they all go to one folder. Links inside fenced code blocks are examples and stay.
3. **Links into the root itself**: inside the root's Markdown, a link to the root's own URL at `main` becomes a relative link.
4. **Identifiers** listed in the map, in every text file. Values match as whole tokens (not inside a longer name or path), longest first, in one pass, so `/usr/bin/odap-x` wins over `odap-x` and no rewrite feeds another. A kind adds or narrows contexts (`workspace/odw/rename_idents.py`, HL-109): a `crate` is also a Cargo key before `.workspace = true` and the like and, in Rust sources, its `snake_case` path (`opendap_input::`); a crate that is also a `binary` is the crate only in `Cargo.toml`, `Cargo.lock` and after `-p` or `--package`, and the binary elsewhere (`odap-boot handoff`); a `binary` is also the last segment of a path (`target/release/odap-vdev-view`); a `path` under `/run`, `/var/lib`, `/var/cache`, `/var/log` or `/etc` is also the value of the systemd key that takes it without its prefix (`RuntimeDirectory=opendap/composer`); an `identifier:user` is rewritten only where it names the user or group (`User=`, `Group=`, `SocketUser=`, `SocketGroup=`, `SupplementaryGroups=`, sysusers.d and tmpfiles.d columns, `~user`, `/home/user`, `chown user:group`), never as a word in prose. A file named after a renamed token moves with it (HL-109): a unit file, its drop-in folder and its wants links (`x.service`, `x.service.d/`), a udev rule (`70-x.rules`), a PAM service under `pam.d/` and a binary under `bin/`, `sbin/` or `libexec/` (never a crate folder, which its path rows move, nor a binary whose new value is a path); two files that would end at one path, or a move onto a file that stays, are a conflict. A tracked link is never read as text: when its target names a token, the plan lists it under `links` with its new target, and `apply` writes it as a link.

**Generated files** are never rewritten. A requirements README (`docs/requirements/README.md` beside a `requirements.toml`) is rendered from its source: the rewrites go to `requirements.toml`, and the README is rendered again from the rewritten TOML, so `odw req render --check` passes after the cut. The plan lists such files under `generated` (path and source); `check` fails `rename.generated:<path>` for a generated file that does not match its source.

**Which roots are cut.** URLs and identifiers are rewritten only for roots already cut: the roots the workspace manifest already lists as their own repository (`opendap-project/<root>`), and ROOT itself, since cuts need not follow RFC 0017's order; without a workspace manifest, the roots before ROOT in that order (`libs`, `tools`, `hats`, `host`, `t1`, `blackbird`). `--cut a,b` overrides both. A reference to a root not cut yet stays until that root's cut.

**Identifier status.** Each identifier row found in the root is one of:

| Status | Meaning |
| --- | --- |
| `apply` | Rewritten: a safe token whose owner root is cut |
| `later` | A safe token whose owner root is not cut yet |
| `manual` | Needs a hand; `reason` says why: `plain-word` (a single word with no separator and no `root`, which may also appear in prose; never a maker key or an `identifier:user`, which are rewritten in their contexts only), `owner-unknown`, `kind-mismatch`, `count-mismatch` |

The optional `root` column names the owner of an identifier row the tool cannot infer (`command:odapkit` → `tools`). Setting it on a plain word also states that the word is the identifier wherever it stands as a whole token, so it is rewritten (`odapkit`, never `odw-docs`); a word that also appears in prose keeps the column empty and stays `manual`. A value written as it appears in text is a token too (`skill:/opendap:requirement`, not the bare word). The owner of an identifier is the row's `root` column; without one, a root named as a token in the new value (`blackbird-composer.service` → `blackbird`, `ODAP_LIBS_DIR` → `libs`); without one, the root of a source repository named in the old value or the notes (`kicad-lib library key` → `libs`). Rows whose action is not `rename` or `merge`, or whose values are not tokens (parentheses, brackets, ellipses, `(removed)`), are not scanned.

## Merge

`merge` is step 2 of a cut. The root's sources are the repositories whose repository row joins the root; each lands in the folder that row names (`--landing <name>=<folder>` when it names none). The temporary clones go in a new folder inside `--work` (created when missing) or in a system temporary folder, and are removed afterwards. For each source, in name order:

1. A fresh clone of one branch (`--branch`, default `main`), with `git clone --no-local --no-tags --single-branch`, from the workspace clone or from `--source <name>=<bundle, URL or clone>`. The source clone is only read: its refs, index, objects and work tree do not change (status runs with `--no-optional-locks`; Git LFS's clean filter may leave a temporary file in its `.git/lfs/tmp`). Every git step runs with `GIT_LFS_SKIP_SMUDGE=1`, so LFS files stay pointers and nothing is downloaded.
2. Its history rewritten under the landing folder, by one of two engines (`--engine`, default `auto`: `filter-repo` when installed, else `fast-export`):

   | Engine | How |
   | --- | --- |
   | `filter-repo` | `git filter-repo --to-subdirectory-filter <folder>` on a second clone. Short commit ids in messages are rewritten to the new ids |
   | `fast-export` | `git fast-export` piped through the tool, which puts every `M` and `D` path (plain or C-quoted) under the folder and passes data blocks byte for byte, into `git fast-import` in a new repository. Messages are unchanged |

   Both engines give the same trees. A source whose landing is the root itself (empty) is not rewritten.
3. The rewritten branch fetched into the new root under `refs/odw-merge/<name>`.

The root's first commit is one merge commit whose parents are the rewritten heads and whose tree is each rewritten head's folder side by side. Its message lists each source's landing, commit count and head, and ends with one `Source-Head: <name> <sha>` trailer per source. `main` points to it, the work tree is checked out, and the temporary refs are removed. Tags are not carried: the archived source repositories keep them, and the rename's URL rule leaves URLs at a tag pointing there. `git log --follow` and blame work across the merge because no file changes in it. A file whose content is identical in several sources (a shared template such as `.gitignore`) can make `git log --follow` cross, at the merge commit, into its twin in another source; `git log --follow --no-merges` gives that file's own history.

**Refusals.** Nothing is created when:

| Code | When |
| --- | --- |
| `merge.no-sources` | The map joins no repository into the root |
| `merge.landing-unknown` | A source's row names no single folder, or the folder is not a plain path |
| `merge.landing-clash` | Two sources land in one folder, or one inside another |
| `merge.missing-source` | No clone, bundle or URL for a source, or the clone is not a repository of its own |
| `merge.no-branch` | The branch does not exist in a source |
| `merge.dirty` | A workspace clone has uncommitted or untracked files (the source is not frozen; `--source` with a bundle or URL of the pushed branch avoids reading another session's clone) |
| `merge.unpushed` | A workspace clone's branch has no upstream, or commits its upstream (as last fetched) does not have |
| `merge.into-exists` | `--into` exists and is not empty |
| `merge.into-inside-source` | `--into` is inside a source clone |
| `merge.no-engine` | `--engine filter-repo` without git filter-repo installed |

A git step that fails after the root is created (`merge.git`) removes what the merge wrote. `--dry-run` runs every refusal check and lists all of them in `problems` (exit 1 when there is one), then the sources and steps.

**Checks and report.** After the merge, for each source: the commit count before and after the rewrite, and that every original commit's tree equals its rewritten commit's tree at the landing folder (`trees_match`, through the commit map). For the root: its commit count equals the sources' total plus the merge, and its object size next to the sources'. A failed check exits 1 and keeps the root for inspection (`merge.mismatch`). Warnings: `merge.lfs` when a source's head holds Git LFS pointers, files whose first line is the pointer's version line (a file that only mentions that line is not one; their objects are in the source's LFS store and are pushed to the new root separately) and `merge.gitlinks` for submodules. The report is `opendap.rename-merge/v1`: printed with `--json`, written to `--report <file>`, and kept with the commit maps (`old new` per line) in `.git/odw-merge/` of the root.

After the merge, `odw rename plan ROOT --root-dir DIR` reads the merged root (`view: root`) and `apply` continues the cut.

**Maker keys** (`mfr:` rows) are rewritten by context, never as whole tokens: a maker key (`Texas_Instruments`, `Murata`, `Diodes-Inc.`) is also the maker's name in prose, and a hyphen does not make a value a key (`G-Switch` is a display name too). The key is rewritten only where the text uses it as one:

| Context | Example |
| --- | --- |
| A library id: the key, a colon and no space | `"Murata:LBES5PL2EL-923"` |
| A library file or folder | `Murata.kicad_sym`, `Murata.pretty`, `${OPENDAP_KICAD_3DMODELS}/Murata.3dshapes/` |
| A path segment followed by a file name with an extension, a further `/`, or a closing backtick or quote | `parts/Murata/GRM.md`, `bga/Micron/x/`, `` `parts/Murata/` `` |
| The value of a `library` field in TOML, JSON or Python (any case) | `library = "Murata"`, `"library": "Murata"`, `LIBRARY = "OpenDAP_Device"` |
| A lib table entry | `(name "Murata")` |
| A code span holding only the key | `` `Murata` `` |

URL text (`Texas-Instruments%20BQ.pdf`), display slashes (`Microchip/Atmel`, `NXP/Nexperia`), prose and footprint names (`Texas_DBV0005A_…`) stay. Files and folders whose path has the key as a segment move with the other moves: a folder named as the key (`parts/Murata/`), or `<key>.kicad_sym`, `<key>.pretty`, `<key>.3dshapes`. A `mfr:` row is never `plain-word`; it still needs an owner (the `root` column, or a source repository in the notes).

## Apply

`apply` refuses, changing nothing, when:

| Code | When |
| --- | --- |
| `rename.no-root` | The root checkout does not exist (the sources are not merged with history yet) |
| `rename.not-toplevel` | `--root-dir` is a folder inside another repository |
| `rename.not-merged` | None of the landing folders is in the root checkout |
| `rename.dirty` | The checkout has uncommitted or untracked files, whoever they belong to |
| `rename.conflict` | The plan has a conflict |

Otherwise it moves every file with `git mv` in two steps through a temporary folder (so case-only renames work on case-insensitive file systems), deletes with `git rm`, removes the folders left empty, and commits the moves alone, so `git log --follow` and blame keep the history. It then writes the rewritten files and commits them separately. Both commits run the root's hooks, in the environment a plain `git commit` has: every git call of the tool drops the tool's own runtime (`audit.hook_env`: uv's virtual environment, first on `PATH` while the tool runs, and the folder variables the dispatcher exports), so a hook's `python3` is never the tool's. The result is the plan document with `mode: apply`, the `base` commit and the two `commits`; `git reset --keep <base>` undoes the cut.

**A content move inside a root** (a domain moved by the map alone, whose plugins, tests and configs need a hand edit before the hooks pass, HL-134) cannot land as two commits: the moves alone would fail the hooks. `--one-commit` makes one commit of the moves and the rewrites; `--no-commit` stages both and commits nothing (`staged: true`, no `commits`), so the hand edits join them in one gated `git commit`. Git still follows each moved file across that commit by content (`git log --follow`), as long as the edits leave most of it unchanged. Pushing is left to the person running the cut.

## Config

`config ROOT` runs after `apply`, in the merged root, and renders what the folders now share. It refuses a missing root (`config.no-root`), uncommitted work (`config.dirty`), a shared file whose copies differ (`config.differs`, naming them), and a root pre-commit configuration beside folder ones (`config.exists`). Otherwise, in one commit `<root>: one shared configuration at the root`:

| What | How |
| --- | --- |
| `LICENSES/`, `.claude/` (settings and rules), `.github/`, `.markdownlint-cli2.jsonc` | Hoisted to the root when every copy is the same: the first copy moves with `git mv` (history follows), the others are removed. `LICENSES/` becomes the union |
| `.pre-commit-config.yaml` | One configuration (below); the folder copies are removed |
| `.gitmodules` | Moved to the root, each submodule's name and `path` under its folder (`hardware/lib/opendap` → `board/hardware/lib/opendap`); the gitlinks are already there after `merge` |
| `.pre-commit-hooks.yaml` | Moved to the root; a `language: script` entry gets the folder as a prefix (`hooks/no-stray-files.sh` → `hooks/hooks/no-stray-files.sh`), since script entries are relative to the repository root |
| Folder `CLAUDE.md` | The managed block is removed, and the file ends with one newline; the root's `CLAUDE.md` carries the only one |
| Root `README.md`, `CLAUDE.md`, `REUSE.toml` | Written when absent, kept when present: the README's folder table (each folder's first README sentence, an image paragraph skipped, its relative links rebased onto the folder) and the former repositories; the CLAUDE.md title, folders, managed block and working rules; REUSE annotations for the root files, `.gitattributes` (and `.gitmodules` when there is one) included. A licence that REUSE.toml names and no folder brought (`CC-BY-SA-4.0`, `MIT`) is copied from the workspace's `LICENSES/` |

Folder `README.md`, `CLAUDE.md`, `REUSE.toml`, `.gitignore` and `.gitattributes` stay. `odw sync --check` then reports the folder copies of root config ([workspace sync](workspace-sync.md#root-config-once-per-root)) until they are hoisted into the root's files. The pre-commit configuration is joined as text, comments kept:

- a remote hook every folder pins identically is kept once, unscoped; one only some folders pin is scoped to them: through `exclude: ^(?!<folder>/)` when it sets no `files`, so the `files` of its manifest still apply (`kicad-erc` keeps `\.kicad_sch$`), else `files: ^<folder>/…`;
- a remote hook served by one of the root's own sources (`toolkit-hooks` inside `tools`) is dropped, and the providing folder's local copy runs for the whole root;
- every other local hook is scoped to its folder and runs inside it: `entry: sh -c 'cd <folder> && <entry>'` when it takes no file names, the folder as a prefix for a script; its name starts with the folder, and an id two folders share gets the folder as a suffix (`requirements-current-host`);
- a pre-push Rust hook (`types: [rust]` with `stages: [pre-push]`, such as clippy and cargo test) gets `types_or: [rust, cargo, cargo-lock]` instead, so a change to `Cargo.toml` or `Cargo.lock` alone (a pin) runs it too; rustfmt, given the file names, stays on Rust files;
- each folder's managed block (`odw sync`) is dropped, and the root gets one at the end: the odw check hooks of its check roots (below, [workspace sync](workspace-sync.md#odw-check-hooks)), so `odw sync --check` passes after the cut;
- a `files` or `exclude` pattern keeps its meaning under the folder: an anchored alternative loses its `^` behind the prefix, an unanchored one becomes `.*(?:…)`; values that need it are quoted (a name holding a colon followed by a space).

The result is `opendap.rename-config/v1`; `odw sync --apply` then renders the root's `.gitignore` and `.gitattributes` blocks.

## Links

`odw rename links` is the link check after the cuts, across the whole workspace instead of one root:

```sh
odw rename links --map rename-map.tsv                        # what is left (opendap.check-result/v1)
odw rename links --map rename-map.tsv --apply                # rewrite what lands, report the rest
odw rename links --map rename-map.tsv --apply --find-in engineering --keep 'data/*.result.json'
```

It reads the tracked files of the workspace and of every repository the workspace manifest names, and of those the manifest of any overlay cloned two folders down names, and fails three kinds of URL:

| Result | URL |
| --- | --- |
| `rename.old-url:<path>:<line>` | Names a source repository of a cut root (above, Which roots are cut) bare or at `main`, `master` or `HEAD`. The message gives the URL the rename's rule makes of it and, when that path does not exist, says so |
| `rename.broken-url:<path>:<line>` | At `main`, into a repository of the workspace, at a path that repository does not track (file or folder) |
| `rename.old-ref:<path>:<line>` | At a tag or commit of an archived source repository (a cut root's source that is not the root itself), or a pre-commit or Cargo pin of one. Archived repositories are deleted at the end of the restructure, so these stop resolving; they are reported, never rewritten |

History stays as it is: files under `history/`, `archive/`, `plans/`, `journal/` or `runs/` at any depth, and `tests/` (test input); `--keep GLOB` adds more (a repository path, matched at any depth). URLs into repositories that are not in the workspace are not judged.

`--apply` rewrites an old URL only when its new path exists, and writes the files without committing (each repository is committed by its owner). `--find-in REPO` points a URL whose path is gone, in a file of a private repository (`private/…`), to the one tracked file of the same name in REPO, not counting the frozen copies under `history/` and `archive/` or test input (a file moved out of a public repository keeps its name: `<public>/blob/main/a/x.md` → `<private>/blob/main/b/x.md`); with no such file, or more than one, the URL is left. A public file never gets a link into a private repository. The last result, `rename.links`, counts what is left. Exit status: 0 nothing left; 1 old, broken or old-ref URLs left; 2 on usage (`rename.no-map`).

## Output

`--json` (the default when stdout is not a terminal) prints one JSON document; `--text` prints one line per item. Errors print `code`, `hint` and `fix` on stderr, and with `--json` an `opendap.error/v1` document (`error.code`, `message`, `hint`, `fix`) on stdout. Usage errors (`rename.no-map`, `rename.unknown-root`, `rename.no-workspace`, `rename.bad-map`, unknown flags) exit 2. The map defaults to `ODAP_RENAME_MAP`.

`check` results: `rename.old-path:<path>` and `rename.old-reference:<path>:<line>` fail; `rename.conflict:<path>` fails; `rename.manual-identifier:<old>` and `rename.missing:<path>` warn; `rename.pending` warns with the count of pending rows, and `rename.cross-root` is skipped with the count of rows another cut moves.

## Limits

- Only Markdown links are rewritten as paths. Paths inside other formats (KiCad library tables, TOML, YAML, scripts) change through identifier rows, the maker-key contexts, or the pending rows' own tools; `check` does not look for them otherwise.
- A maker-key context the table does not list (a path built in code, a cache path that follows the display name) is left for a hand.
- `merge` joins one branch per source and no tags; it creates no GitHub repository and pushes nothing. `apply` and `config` do not archive repositories or update `repos.tsv`. `--structure-only` applies to the root being cut; a later cut reads the earlier root's map rows for its URLs, and skips the rows its checkout shows have not landed.
