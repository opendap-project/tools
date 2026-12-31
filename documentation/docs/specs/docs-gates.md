# Docs gates

- **Status:** draft
- **Tool:** `odw docs` (`documentation/odw/docs.py`); method behind it: living docs (maintainers)

Docs are a maintained product: the gates below keep them correct on every commit, so the practice holds without anyone remembering it.

## Header

A spec, ADR or RFC starts with its title and a header: the bullet list of `- **Key:** value` items right after the title (`Status`, `Date`, `Requirements`, `Supersedes`, `Affected repositories`, …). `Status` starts with one word of the vocabulary: `draft`, `accepted`, `confirmed`, `superseded`, `withdrawn`, `implemented`; what follows the word (a date, the decision that set it) is free text.

## Gates (`odw docs check PATH...`)

A directory path is searched for Markdown, leaving out build trees (`target/`, `node_modules/`, `*.noindex`), vendored third-party code (`vendor/`), test fixtures (`tests/fixtures/`: data, not docs) and linked worktrees below it (a folder whose `.git` is a file: another task's copy of a repository, checked on its own).

| Rule | Severity | Finds |
|---|---|---|
| `link` | error | A relative link whose target does not exist |
| `cross-repo-link` | error | A relative link that leaves the repository; links between repositories are GitHub URLs |
| `private-link` | error | A link from a public repository to a private one (names from the private overlay's manifest, when present); private repositories may link each other by GitHub URL |
| `term` | error | Project terms in lower case outside code: `Open Source`, `Open Hardware`, `Digital Audio Player` |
| `working-note` | warning | `for now`, `not started`, `TODO`, `FIXME`, `will take this over`, and `next step` when it announces the document's own work (`Next step:`, `the next step is`), outside an `## Open items` section and outside a private repository's `plans/` folders, where working notes belong. Wording in double quotes, and `next step` as what a message tells the user (`the reason and the next step`), is not a working note |
| `status` | warning | A header status outside the vocabulary |

`--strict` makes warnings fail. `--json` prints `opendap.check-result/v1`: one result per finding, `fail` for an error (and for a warning with `--strict`), `warn` otherwise, with the path and line. Code spans and fenced blocks are not checked for terms or working notes.

## Index (`odw docs index DOCS_DIR [--check | --dry-run]`)

`docs/README.md` keeps its own introduction; the table of documents (title and status of every Markdown file under `docs/`, requirements READMEs excepted) is generated between `<!-- index:start -->` and `<!-- index:end -->`. `--readme PATH` puts the table in another README (an RFC repository indexes `text/` from its root README); `--check` fails when it is stale; `--dry-run` says whether the table would change and writes nothing.

## Changelog (`odw docs changelog COMPONENT... [--check | --dry-run]`)

Writes `COMPONENT/CHANGELOG.md` for a component folder (a repository root, or a component of a monorepo such as t1's `board/`) from three sources only: the repository's release tags (`v` followed by dot-separated numbers), the component's ADRs (`docs/adr/NNNN-*.md`: number, title, status word, `superseded by ADR NNNN` when the status names it, date) and the `Version` header item of its specs (`docs/specs/*.md`). One section per release that touched the component, newest first: the ADRs it added, the specs whose version it changed (with the version before), and the subject of each of its commits that touched the component, as typed: a Markdown link keeps its text, and a backslash, `*`, `_` or backtick is escaped, so a subject never turns into markup. `Unreleased` compares the working tree with the last tag and lists decisions and spec versions only: commits enter with the tag that releases them, so the file stays current between releases and `--check` fails only when an ADR, a spec version or a tag changed. A spec states its version in the header; its file name carries none. A spec is matched across releases by its path: between two tags, and between the last tag and the index for `Unreleased`, a path git pairs as a rename (`git diff -M`, content similarity) end to end or in one of the commits between them (a spec renamed in one commit and rewritten in another, chained commit by commit; a deletion ends the chain) is the same spec, so a renamed or retitled spec keeps its previous version (`was X`); a spec deleted in one release and added again later is a new one. Lines show the spec's current title.

## RFC application (`odw docs rfc-status [--workspace DIR] [--write DIR [--dry-run]] [--json]`)

An accepted RFC becomes Implemented when every repository it affects has recorded the outcome. The tool reads each RFC in the rfcs repository's `text/` and reports one row per affected repository:

- **Affected repositories.** The header item `Affected repositories`, inline or as a bullet list under it: repository names as in the workspace manifests (`workspace` for the workspace root), separated by commas, semicolons or "and". A note in parentheses after a name is ignored, except `(formerly X)`, `(from X)` and `(becomes Y)`, which declare a rename that every RFC may use. Text before a colon is ignored.
- **Former repositories.** A name that is not in the workspace manifests is followed through the declared renames, then looked up in the public manifest's `[[former]]` tables (`name`, `path`; the workspace's `former-repos.tsv`, header `name<TAB>path`, where the manifest has none): a repository merged into a root ([RFC 0017](https://github.com/opendap-project/rfcs/blob/main/text/0017-naming-and-topology.md) §2) resolves to the workspace folder that holds its content now, such as `hat-standard` to `public/hats/standard`, reported as `hats/standard`. A path that is absolute or leaves the workspace is ignored. Accepted RFCs keep the names they were accepted with.
- **Recorded.** A Markdown or TOML file under one of the repository's or folder's `docs/requirements/`, `docs/adr/` or `docs/specs/` cites the RFC by number (`RFC 0000`, `RFCs 0000 and 0000`) or by its GitHub URL. Every `docs/` folder counts: its own and each component's (`board/docs/`, `faceplates/touch/docs/`), never one inside a nested repository or a hidden folder (`.state/`). A repository or folder without its own `docs/requirements/` or `docs/adr/` (the workspace root, whose `docs/` holds only specs; rfcs; a root made of components) may also record it in its `README.md` or `CONTRIBUTING.md`, with the same citation forms; a generated index (`<!-- index:start -->` to `<!-- index:end -->`) lists every RFC and does not count.

| Row state | Meaning |
|---|---|
| `recorded` | The repository cites the RFC; the citing files are listed |
| `missing` | The repository is cloned and cites nothing |
| `absent` | The repository is in the workspace manifest but not cloned here, or holds the folder of a former repository and is not cloned |
| `unresolved` | The name matches no repository, no declared rename and no former repository, or the folder its `[[former]]` entry names is not in its cloned root |

The check fails (exit status 1) when an RFC whose status is `accepted` or `implemented` has a `missing` or `unresolved` row, or no `Affected repositories` item; `absent` rows never fail, since checkouts differ in access. Accepted RFCs whose rows are all `recorded` are listed as ready to be marked Implemented. Exit status 2 is a usage error or a workspace without an rfcs repository (`workspace.no_rfcs`). `--json` prints the report as `opendap.rfc-status/v1`; `--dry-run` with `--write` names the file and writes nothing; `--write DIR` writes `DIR/rfc-application.toml` (generated, never edited by hand: one `[[rfc]]` table per RFC, one `[[rfc.row]]` per affected repository).

## ADR front matter (`odw docs adr ADR_DIR...`)

An ADR's front matter is its header, read with keys in lower case, and is the only part of an accepted ADR that changes later: the decision text stays as it was accepted. It follows `opendap.adr-front-matter/v1` ([`schemas/adr-front-matter.schema.json`](../../../schemas/adr-front-matter.schema.json)):

| Key | Required | Value |
|---|---|---|
| `Status` | yes | `Draft`, `Accepted` or `Withdrawn`, optionally `(YYYY-MM-DD).`; or `Superseded by [ADR NNNN](file)`, optionally dated. Nothing else: a scope, a reason or a history goes into the keys below |
| `Date` | yes | `YYYY-MM-DD`, optionally `(decision taken YYYY-MM-DD)` |
| `Basis` | no | The requirements, decisions and sources the decision rests on |
| `Supersedes` | no | The ADRs it replaces whole, as links; each names it in its `Status` |
| `Amends` | no | The ADRs it changes in part, as links, with the part; each names it in `Amended by` |
| `Amended by` | no | The later ADRs that change it in part, each with its date and the part |
| `Replaces` | no | An earlier choice made outside an ADR (a BOM line) that the decision replaces |
| `Why restated` | no | Why an unchanged decision is stated again in a new ADR |
| `Notes` | no | Facts learned after acceptance that no ADR changed, each starting with its date in parentheses |

| Rule | Finds |
|---|---|
| `adr-name` | A file not named `NNNN-slug.md`, or a title `# ADR NNNN:` with another number |
| `adr-header` | Front matter that fails the schema: a status with prose, an unknown key (`Decided by`, `Note (date)`), an undated note |
| `adr-amendment-in-body` | An `## Amendment` section in the body |
| `adr-reciprocal` | Within one folder, a `Supersedes` or `Amends` link the other ADR does not answer with `Superseded by` or `Amended by`, or the reverse; links to another component's ADRs are not followed |

Every finding is an error; `--json` prints `opendap.check-result/v1`. The shared hook `adr-front-matter` runs it on each folder that holds a changed ADR, in the pinned tools checkout's uv project (which pins `jsonschema`), so it needs `uv` on the host and nothing from the consumer's Python; a repository adopts it once its ADRs pass.

## Accepted ADRs

An accepted ADR is never rewritten: a change of decision is a new ADR that supersedes it. Editorial corrections that leave the meaning unchanged (capitalisation of project terms, a broken link, a typo) are allowed and say so in the commit message.
