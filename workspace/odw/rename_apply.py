"""odw rename apply: the plan performed in the merged root checkout (docs/specs/rename.md, apply).

Moves go through a temporary folder with `git mv` (so case-only renames work on case-insensitive file systems),
deletes with `git rm`; then the rewritten files are written. Two commits by default (the moves alone, then the
references), one (--one-commit), or none (--no-commit: everything staged for the hand edits before one gated
commit, HL-134). Never pushes.
"""
import pathlib

from odw import rename_idents as ri
from odw.rename import TMP, Refused, _git, _inside, _rel, build, document

def _prune(root_dir, rels):
    for rel in sorted({str(pathlib.PurePosixPath(r).parent) for r in rels}, key=len, reverse=True):
        d = root_dir / rel
        while d != root_dir and d.is_dir() and not any(d.iterdir()):
            d.rmdir()
            d = d.parent


COMMITS = ("two", "one", "none")


def apply(m, root, ws, root_dir, cut, kinds=None, structure_only=False, commits_mode="two"):
    """Perform the plan. commits_mode: "two" commits the moves alone, then the references (git log --follow
    sees pure renames); "one" commits both together, for a content move whose first commit alone would fail the
    hooks; "none" leaves both staged, for the hand edits that make the one gated commit pass."""
    if root_dir is None or not (root_dir / ".git").exists():
        raise Refused("rename.no-root", f"no root checkout at {root_dir}",
                      "apply runs in the root repository after its sources are merged into it with history "
                      "(RFC 0017 §7 step 2); plan works on the sources before that",
                      f"odw rename plan {root} --root-dir <merged {root} checkout>")
    top = pathlib.Path(_git(root_dir, "rev-parse", "--show-toplevel").strip()).resolve()
    if top != root_dir.resolve():
        raise Refused("rename.not-toplevel", f"{root_dir} is inside {top}, not a root checkout",
                      "pass the root repository's own folder", f"odw rename apply {root} --root-dir {top}")
    landed = [s.landing for s in m.sources_of(root) if s.landing]
    if landed and not any((root_dir / d).is_dir() for d in landed):
        raise Refused("rename.not-merged", f"none of {', '.join(landed)} is in {root_dir}",
                      "the sources are not merged into the root yet (RFC 0017 §7 step 2)",
                      f"ls {root_dir}")
    dirty = _git(root_dir, "status", "--porcelain=v1", "--untracked-files=all").splitlines()
    if dirty:
        raise Refused("rename.dirty", f"{len(dirty)} uncommitted or untracked files: "
                      + ", ".join(l[3:] for l in dirty[:5]),
                      "apply never runs over uncommitted work, yours or someone else's; commit, or ask its owner",
                      f"git -C {root_dir} status")
    plan = build(m, root, ws, root_dir, cut, kinds, structure_only)
    if plan.conflicts:
        raise Refused("rename.conflict", f"{len(plan.conflicts)} conflicting targets, first {plan.conflicts[0]['path']}",
                      "two rows move files to one path, or a target exists; fix the rename map",
                      f"odw rename plan {root} --root-dir {root_dir} --json")
    base, commits = _git(root_dir, "rev-parse", "HEAD").strip(), []
    if plan.moves or plan.deletes:
        tmp = [(mv, f"{TMP}/{n}") for n, mv in enumerate(plan.moves)]
        for mv, t in tmp:  # two steps, so case-only renames work on case-insensitive file systems
            _inside(root_dir, t).parent.mkdir(parents=True, exist_ok=True)
            _git(root_dir, "mv", "--", _rel(mv["from"], root_dir), t)
        for d in plan.deletes:
            _git(root_dir, "rm", "-q", "--", _rel(d["path"], root_dir))
        _prune(root_dir, [mv["from"] for mv in plan.moves] + [d["path"] for d in plan.deletes])
        for mv, t in tmp:
            _inside(root_dir, mv["to"]).parent.mkdir(parents=True, exist_ok=True)
            _git(root_dir, "mv", "--", t, mv["to"])
        _prune(root_dir, [t for _, t in tmp])
        if commits_mode == "two":
            _git(root_dir, "commit", "-q", "-m", f"{root}: moves and deletes from the rename map\n\n"
                 f"{len(plan.moves)} moves, {len(plan.deletes)} deletes (odw rename apply {root}).")
            commits.append(_git(root_dir, "rev-parse", "HEAD").strip())
    if plan.texts or plan.links:
        for rel, text in plan.texts.items():
            _inside(root_dir, rel).write_text(text)
        ri.relink(root_dir, {lk["path"]: lk["target"] for lk in plan.links})
        _git(root_dir, "add", "--", *plan.texts, *[lk["path"] for lk in plan.links])
        if commits_mode == "two":
            _git(root_dir, "commit", "-q", "-m", f"{root}: references from the rename map\n\n"
                 f"{len(plan.edits)} link, URL and identifier rewrites and {len(plan.generated)} generated files "
                 f"rendered again, in {len(plan.texts)} files "
                 f"(odw rename apply {root}).")
            commits.append(_git(root_dir, "rev-parse", "HEAD").strip())
    staged = bool(_git(root_dir, "diff", "--cached", "--name-only").strip())
    if commits_mode == "one" and staged:
        _git(root_dir, "commit", "-q", "-m", f"{root}: content move from the rename map\n\n"
             f"{len(plan.moves)} moves, {len(plan.deletes)} deletes, {len(plan.edits)} link, URL and identifier "
             f"rewrites and {len(plan.generated)} generated files rendered again (odw rename apply {root}).")
        commits.append(_git(root_dir, "rev-parse", "HEAD").strip())
    return document(plan, "apply", base=base, commits=commits,
                    **({"staged": staged} if commits_mode == "none" else {}))
