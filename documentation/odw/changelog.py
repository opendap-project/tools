"""odw docs changelog: a component's CHANGELOG.md, generated from the repository's tags, its ADRs and its specs.

A component is a folder with docs/ (a repository root, or a component of a monorepo such as t1's board/). Each
release is a `v*` tag of the repository that touched the component; its section lists the ADRs the release
added, the specs whose `Version` header item it changed, and the subject of every commit in the release that
touched the component. "Unreleased" lists the same for the working tree against the last tag, without commits:
commits enter the changelog with the tag that releases them, so the file stays current between releases and
changes only when an ADR, a spec version or a tag does. The output depends on the tree and the tags only.
A spec is matched across releases by its path, following the renames git detects between the two refs.
"""
import os
import pathlib
import re
import subprocess
import tempfile

from odw import docs

ADR_NAME = re.compile(r"^(\d{4})-.*\.md$")
SEMVER_TAG = re.compile(r"^v\d+(\.\d+)*$")


def _env():
    """The environment without a hook's GIT_* variables (they would point git at the committed repository)."""
    return {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, "LC_ALL": "C"}


def _git(repo, *args):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=_env())
    if r.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout


def _toplevel(path):
    return pathlib.Path(_git(path, "rev-parse", "--show-toplevel").strip())


def tags(repo):
    """The repository's release tags, oldest first: [(tag, date)]."""
    out = []
    for t in _git(repo, "tag", "--list", "v*", "--sort=v:refname").split():
        if SEMVER_TAG.match(t):
            out.append((t, _git(repo, "log", "-1", "--format=%cs", t).strip()))
    return out


def _files_at(repo, ref, folder):
    """{relative path: text} of the Markdown files under folder at ref (None: the working tree)."""
    if ref is None:
        base, root = repo / folder, repo.resolve()
        if not base.is_dir() or not base.resolve().is_relative_to(root):
            return {}
        # a link (to a file or out of the repository) is not a document of the component
        return {p.relative_to(repo).as_posix(): p.read_text(errors="replace") for p in sorted(base.glob("*.md"))
                if p.is_file() and not p.is_symlink() and p.resolve().is_relative_to(root)}
    names = _git(repo, "ls-tree", "--name-only", f"{ref}:{folder}") if _exists(repo, ref, folder) else ""
    return {f"{folder}/{n}": _git(repo, "show", f"{ref}:{folder}/{n}") for n in names.split() if n.endswith(".md")}


def _exists(repo, ref, path):
    return subprocess.run(["git", "-C", str(repo), "cat-file", "-e", f"{ref}:{path}"],
                          capture_output=True, env=_env()).returncode == 0


def _status(text):
    """The status word of a header (docs-gates vocabulary), with the ADR that supersedes it when it names one."""
    m = re.match(r"\W*(\w+)", text)
    word = m.group(1).lower() if m else ""
    by = re.search(r"superseded by \[?(ADR \d+)", text, re.I)
    return f"superseded by {by.group(1)}" if word == "superseded" and by else word


def _adrs(files):
    """{number: (title, status, date)} of the ADR files."""
    out = {}
    for path, text in files.items():
        m = ADR_NAME.match(pathlib.PurePosixPath(path).name)
        if m:
            h = docs.header(text)
            title = docs._title(text) or path
            out[m.group(1)] = (re.sub(r"^ADR \d+:\s*", "", title), _status(h.get("status", "")), h.get("date", ""))
    return out


def _versions(files):
    """{spec path: (title, version)} of the specs with a `Version` header item."""
    out = {}
    for path, text in files.items():
        m = re.match(r"\s*v?(\d+(?:\.\d+)*)", docs.header(text).get("version", ""))
        if m:  # the number only: an older header kept notes after it
            out[path] = (docs._title(text) or path, m.group(1))
    return out


def _pairs(text):
    """{old path: new path} of the R lines of a `--name-status` listing."""
    out = {}
    for line in text.splitlines():
        cols = line.split("\t")
        if cols[0].startswith("R") and len(cols) == 3:
            out[cols[1]] = cols[2]
    return out


def _deleted(text):
    """The paths of the D lines of a `--name-status` listing."""
    return {cols[1] for cols in (line.split("\t") for line in text.splitlines()) if cols[0] == "D" and len(cols) == 2}


def renames(repo, old, new, folder):
    """{new path: old path} of the files renamed under folder from ref old to ref new (None: the index, where a
    commit's staged renames are). A spec is the same spec across releases when its path is the same or git pairs
    the two paths as a rename (`git diff -M`): between old and new as a whole, and commit by commit in between,
    since a file renamed in one commit and rewritten in another may no longer look like a rename end to end. A
    file deleted and later added again is not paired."""
    end = "HEAD" if new is None else new
    chain = {}  # old path -> current path, composed commit by commit, oldest first
    log = _git(repo, "log", "-M", "--reverse", "--name-status", "--format=%x00", f"{old}..{end}", "--", folder)
    steps = [(_pairs(block), _deleted(block)) for block in log.split("\x00")]
    if new is None:
        staged = _git(repo, "diff", "-M", "--name-status", "--cached", "HEAD", "--", folder)
        steps.append((_pairs(staged), _deleted(staged)))
    for step, gone in steps:
        for a, b in step.items():
            origin = next((o for o, cur in chain.items() if cur == a), a)
            chain[origin] = b
        chain = {o: cur for o, cur in chain.items() if cur not in gone}  # deleted: a later file there is new
    end_to_end = ["diff", "-M", "--name-status", old] + (["--cached"] if new is None else [new]) + ["--", folder]
    chain.update(_pairs(_git(repo, *end_to_end)))
    return {cur: o for o, cur in chain.items() if cur != o}


def _plain(subject):
    """A commit subject as list text, shown as typed: a Markdown link keeps its text (its target may be a fragment of
    another file), and the characters Markdown reads as markup (backslash, `*`, `_`, backtick) are escaped."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", subject)
    return re.sub(r"([\\*_`])", r"\\\1", text)


def _section(adr_new, adr_old, ver_new, ver_old, commits, moved=None):
    lines = []
    added = sorted(set(adr_new) - set(adr_old))
    if added:
        lines += ["### Decisions", ""]
        for n in added:
            title, status, date = adr_new[n]
            meta = ", ".join(x for x in (status, date) if x)
            lines.append(f"- ADR {n}: {title}" + (f" ({meta})" if meta else ""))
        lines.append("")
    moved = moved or {}
    changed = []
    for path, (title, v) in ver_new.items():
        old = ver_old.get(moved.get(path, path), (None, None))[1]
        if old != v:
            changed.append((title, old, v))
    changed.sort()
    if changed:
        lines += ["### Specs", ""]
        for t, old, v in changed:
            lines.append(f"- {t}: version {v}" + (f" (was {old})" if old else ""))
        lines.append("")
    if commits:
        lines += ["### Changes", ""] + [f"- {c}" for c in commits] + [""]
    return lines or ["No change.", ""]


def repo_name(repo):
    """The repository's name, the same in every clone and worktree: its origin remote's last path segment, else
    the folder of its main working tree (a worktree's own folder name is the checkout's, not the repository's)."""
    r = subprocess.run(["git", "-C", str(repo), "remote", "get-url", "origin"], capture_output=True, text=True,
                       env=_env())
    url = r.stdout.strip().rstrip("/")
    if r.returncode == 0 and url:
        name = re.split(r"[/:]", url)[-1]
        return name[:-4] if name.endswith(".git") else name
    common = pathlib.Path(_git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").strip())
    return common.parent.name if common.name == ".git" else common.name


def render(component):
    """The CHANGELOG.md text of a component folder."""
    component = pathlib.Path(component).resolve()
    repo = _toplevel(component)
    rel = component.relative_to(repo).as_posix()
    rel = "" if rel == "." else rel
    pre = f"{rel}/" if rel else ""
    adr_dir, spec_dir = f"{pre}docs/adr", f"{pre}docs/specs"
    name = rel or repo_name(repo)
    out = [f"# Changelog: {name}", "",
           "Generated by `odw docs changelog` from the repository's release tags, this component's ADRs and the "
           "`Version` header item of its specs; do not edit it. A release lists the subject of each of its commits "
           "that touched the component; Unreleased lists decisions and spec versions only, since commits enter with "
           "the tag that releases them.", ""]
    rel_tags = tags(repo)
    state = lambda ref: (_adrs(_files_at(repo, ref, adr_dir)), _versions(_files_at(repo, ref, spec_dir)))  # noqa: E731
    last = rel_tags[-1][0] if rel_tags else None
    adr_now, ver_now = state(None)
    adr_last, ver_last = state(last) if last else ({}, {})
    moved = renames(repo, last, None, spec_dir) if last else {}
    out += ["## Unreleased", ""] + _section(adr_now, adr_last, ver_now, ver_last, [], moved)
    sections = []
    prev, adr_prev, ver_prev = None, {}, {}
    for tag, date in rel_tags:
        rng = f"{prev}..{tag}" if prev else tag
        commits = [_plain(c) for c in _git(repo, "log", "--format=%s", rng, "--", rel or ".").splitlines() if c]
        adr_t, ver_t = state(tag)
        moved = renames(repo, prev, tag, spec_dir) if prev else {}
        body = _section(adr_t, adr_prev, ver_t, ver_prev, commits, moved)
        if body != ["No change.", ""]:
            sections.append([f"## {tag} ({date})", ""] + body)
        prev, adr_prev, ver_prev = tag, adr_t, ver_t
    for s in reversed(sections):
        out += s
    return "\n".join(out).rstrip("\n") + "\n"


def write(component):
    """Write CHANGELOG.md through a temporary file replaced over it (never through a link at that name)."""
    component = pathlib.Path(component).resolve()
    path = component / "CHANGELOG.md"
    if path.is_symlink():
        raise ValueError(f"{path} is a symbolic link; the changelog is a plain file")
    text = render(component)
    fd, tmp = tempfile.mkstemp(dir=component, prefix=".CHANGELOG.", suffix=".tmp")  # exclusive, unpredictable
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(text)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def is_current(component):
    p = pathlib.Path(component) / "CHANGELOG.md"
    return p.is_file() and p.read_text() == render(component)
