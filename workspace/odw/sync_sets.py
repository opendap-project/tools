"""odw sync: the template sets, the workspace's and each overlay's.

The workspace's templates (default <workspace>/templates) govern any repository their sync.toml globs match. An
overlay (a repository list two folders down that odw.workspace trusts: private/<repo>/repos.tsv, owned by this user)
may carry its own set, <overlay>/templates/sync.toml, for boilerplate that only its repositories share. That set
governs only the repositories its own list names, whatever its globs say, and a template name in it resolves in the
overlay's templates first, then in the workspace's: an overlay reuses a shared template without copying it.
Spec: docs/specs/workspace-sync.md.
"""
import dataclasses
import fnmatch
import pathlib
import tomllib

from odw import clikit, workspace

_owned = clikit.owned


@dataclasses.dataclass(frozen=True)
class TemplateSet:
    dir: pathlib.Path          # the folder that holds this set's sync.toml
    search: tuple              # the folders a template name resolves in, in order
    scope: frozenset = None    # the repositories the set may govern; None: any

    def manifest(self):
        return tomllib.loads((self.dir / "sync.toml").read_text())

    def template(self, name):
        """The file a template name of this set resolves to; sync.invalid when no folder of the set has it."""
        for d in self.search:
            if (d / name).is_file():
                return d / name
        raise clikit.CliError("sync.invalid", f"template {name!r} of {self.dir / 'sync.toml'} is in no template folder",
                              f"a template name resolves in {', '.join(str(d) for d in self.search)}",
                              "odw sync --check --json")

    def governs(self, repo, globs, exclude=()):
        """Whether an entry of this set (its `repos` and `exclude` globs) applies to `repo`."""
        if self.scope is not None and repo not in self.scope:
            return False
        return any(fnmatch.fnmatch(repo, g) for g in globs) and not any(fnmatch.fnmatch(repo, g) for g in exclude)


def as_set(templates):
    """A TemplateSet for a bare templates folder (governs any repository, resolves only there)."""
    if isinstance(templates, TemplateSet):
        return templates
    t = pathlib.Path(templates)
    return TemplateSet(t, (t,))


def sets(ws, templates):
    """The workspace's set, then each trusted overlay's that has a templates/sync.toml, in list order."""
    ws, base = pathlib.Path(ws), as_set(templates)
    out = [base]
    for f in workspace.lists(ws):
        if f.parent == ws or f.parent.parent != ws / "private" or not _owned(f):
            continue
        d = f.parent / "templates"
        if (d / "sync.toml").is_file():
            scope = frozenset(r.path for r in workspace.rows(ws) if r.source == f)
            out.append(TemplateSet(d, (d, base.dir), scope))
    return out
