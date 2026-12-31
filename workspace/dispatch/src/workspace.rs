//! The workspace and its manifest (`manifest.toml`, `opendap.workspace-manifest/v1`; a `repos.tsv` where
//! there is none yet): where the workspace is, its roots in manifest order, and `ODAP_<NAME>_DIR`, which
//! moves a root. The one place the dispatch reads the manifest. When the public manifest names a private
//! overlay (`[overlay]`) and it is cloned, the overlay's own manifest adds its roots after the public ones.

use std::path::{Path, PathBuf};

use crate::discovery::Host;

/// A root of the workspace manifest.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Root {
    /// The path from the workspace (`public/blackbird`).
    pub path: String,
    /// The repository's name without its owner (`toolkit-host`).
    pub name: String,
}

/// The workspace manifest's file name and schema.
pub const MANIFEST: &str = "manifest.toml";
pub const MANIFEST_SCHEMA: &str = "opendap.workspace-manifest/v1";
/// The list the manifest replaced, still read where a workspace has no manifest.
pub const LEGACY: &str = "repos.tsv";

#[derive(serde::Deserialize)]
struct ManifestFile {
    schema: Option<String>,
    #[serde(default)]
    repository: Vec<ManifestRepository>,
    overlay: Option<ManifestOverlay>,
}

#[derive(serde::Deserialize)]
struct ManifestOverlay {
    path: String,
}

#[derive(serde::Deserialize)]
struct ManifestRepository {
    path: String,
    repository: String,
}

/// The `[[repository]]` rows of a workspace manifest, in order; `None` when the text is not TOML or its
/// `schema` is not the workspace manifest's (a devkit release or a part record is also a `manifest.toml`).
pub fn parse_manifest(text: &str) -> Option<Vec<Root>> {
    parse_workspace_manifest(text).map(|(roots, _)| roots)
}

/// The rows of a workspace manifest and the folder of the private overlay it names (`[overlay] path`), when it
/// names one inside the workspace.
pub fn parse_workspace_manifest(text: &str) -> Option<(Vec<Root>, Option<String>)> {
    let file: ManifestFile = toml::from_str(text).ok()?;
    if file.schema.as_deref() != Some(MANIFEST_SCHEMA) {
        return None;
    }
    let overlay = file
        .overlay
        .and_then(|o| root_row(&o.path, "").map(|r| r.path));
    let roots = file
        .repository
        .into_iter()
        .filter_map(|r| root_row(&r.path, &r.repository))
        .collect();
    Some((roots, overlay))
}

/// The public manifest's roots, then the roots of the overlay's manifest when the overlay is cloned (only rows
/// under `private/`; a row already listed is read once; the overlay's own `[overlay]` is never followed). No manifest: `repos.tsv`.
fn listed_roots(host: &dyn Host, ws: &Path) -> Option<Vec<Root>> {
    let Some((mut listed, overlay)) = host
        .read_to_string(&ws.join(MANIFEST))
        .and_then(|t| parse_workspace_manifest(&t))
    else {
        return host
            .read_to_string(&ws.join(LEGACY))
            .map(|t| parse_repos(&t));
    };
    let private = overlay
        .and_then(|o| host.read_to_string(&ws.join(o).join(MANIFEST)))
        .and_then(|t| parse_manifest(&t))
        .unwrap_or_default();
    for root in private {
        if root.path.starts_with("private/") && !listed.iter().any(|r| r.path == root.path) {
            listed.push(root);
        }
    }
    Some(listed)
}

/// One row, kept only when its path stays inside the workspace (no absolute path, no `..`).
fn root_row(path: &str, repo: &str) -> Option<Root> {
    let path = path.trim();
    if path.is_empty()
        || path.starts_with('#')
        || path.starts_with('/')
        || path.split('/').any(|p| p == "..")
    {
        return None;
    }
    let name = repo.trim().rsplit('/').next().unwrap_or(repo).to_string();
    Some(Root {
        path: path.to_string(),
        name,
    })
}

/// The rows of `repos.tsv` (a header line, then `path<TAB>owner/repository`).
pub fn parse_repos(text: &str) -> Vec<Root> {
    text.lines()
        .skip(1)
        .filter_map(|line| {
            let mut cols = line.split('\t');
            let path = cols.next()?;
            let repo = cols.next()?;
            root_row(path, repo)
        })
        .collect()
}

/// `ODAP_<NAME>_DIR` for a repository name: upper case, every other character an underscore
/// (`blackbird` → `ODAP_BLACKBIRD_DIR`, `.github` → `ODAP_GITHUB_DIR`).
pub fn root_env_var(name: &str) -> String {
    let mut s: String = name
        .chars()
        .map(|c| {
            if c.is_ascii_alphanumeric() {
                c.to_ascii_uppercase()
            } else {
                '_'
            }
        })
        .collect();
    while s.starts_with('_') {
        s.remove(0);
    }
    while s.ends_with('_') {
        s.pop();
    }
    format!("ODAP_{s}_DIR")
}

/// A workspace root resolved to a folder (`ODAP_<NAME>_DIR` overrides the manifest's path).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ResolvedRoot {
    pub root: Root,
    pub dir: PathBuf,
}

/// The roots of the workspace manifest, in manifest order, then the cloned overlay's. Outside a workspace, the tool folders whose
/// `fallback` variables are set (`ODAP_TOOLS_DIR`, set by a pinned or worktree run), in that order; a folder already listed, or directly below one listed, is read once.
pub fn roots(host: &dyn Host, workspace: Option<&Path>, fallback: &[String]) -> Vec<ResolvedRoot> {
    let listed = workspace.and_then(|ws| listed_roots(host, ws));
    let Some(listed) = listed else {
        return variable_roots(host, fallback);
    };
    let ws = workspace.unwrap_or(Path::new(""));
    listed
        .into_iter()
        .map(|root| {
            let dir = match host.var(&root_env_var(&root.name)) {
                Some(v) if !v.is_empty() => PathBuf::from(v),
                _ => ws.join(&root.path),
            };
            ResolvedRoot { root, dir }
        })
        .collect()
}

fn variable_roots(host: &dyn Host, vars: &[String]) -> Vec<ResolvedRoot> {
    let mut out: Vec<ResolvedRoot> = Vec::new();
    for var in vars {
        let Some(v) = host.var(var).filter(|v| !v.is_empty()) else {
            continue;
        };
        let dir = PathBuf::from(&v);
        if out
            .iter()
            .any(|r| r.dir == dir || dir.parent() == Some(r.dir.as_path()))
        {
            continue;
        }
        let name = var
            .trim_start_matches("ODAP_")
            .trim_end_matches("_DIR")
            .to_lowercase()
            .replace('_', "-");
        out.push(ResolvedRoot {
            root: Root { path: v, name },
            dir,
        });
    }
    out
}

/// True when `dir` holds the workspace manifest (a `manifest.toml` with its schema) or a `repos.tsv`.
pub fn holds_manifest(dir: &Path) -> bool {
    std::fs::read_to_string(dir.join(MANIFEST))
        .ok()
        .and_then(|t| parse_manifest(&t))
        .is_some()
        || dir.join(LEGACY).is_file()
}

/// The nearest folder at or above `start` that holds the workspace manifest (or a `repos.tsv`).
pub fn find_workspace(start: &Path) -> Option<PathBuf> {
    start
        .ancestors()
        .find(|d| holds_manifest(d))
        .map(Path::to_path_buf)
}

/// The workspace: `ODAP_WORKSPACE_DIR`, else the folder above this executable (links resolved) that
/// holds the workspace manifest. Never the current folder: a checkout someone else made would then choose what
/// `odw` runs.
pub fn workspace() -> Option<PathBuf> {
    if let Some(v) = std::env::var_os("ODAP_WORKSPACE_DIR").filter(|v| !v.is_empty()) {
        return Some(PathBuf::from(v));
    }
    let exe = std::env::current_exe().ok()?.canonicalize().ok()?;
    exe.parent().and_then(find_workspace)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn repos_rows_and_env_names() {
        let roots = parse_repos(
            "path\trepository\npublic/blackbird\topendap-project/blackbird\npublic/.github\topendap-project/.github\n\n",
        );
        assert_eq!(roots.len(), 2);
        assert_eq!(
            roots[0],
            Root {
                path: "public/blackbird".into(),
                name: "blackbird".into()
            }
        );
        assert_eq!(root_env_var(&roots[0].name), "ODAP_BLACKBIRD_DIR");
        assert_eq!(root_env_var(&roots[1].name), "ODAP_GITHUB_DIR");
        assert_eq!(root_env_var("virtual-devices"), "ODAP_VIRTUAL_DEVICES_DIR");
    }

    #[test]
    fn manifest_rows_and_other_manifests() {
        let text = "schema = \"opendap.workspace-manifest/v1\"\n[overlay]\npath = \"private/o\"\nrepository = \"o/o\"\n\
            [[repository]]\npath = \"public/tools\"\nrepository = \"opendap-project/tools\"\nvisibility = \"public\"\n\
            [[repository]]\npath = \"../up\"\nrepository = \"o/up\"\nvisibility = \"public\"\n\
            [[former]]\nname = \"old\"\npath = \"public/tools/old\"\n";
        let roots = parse_manifest(text).expect("a workspace manifest");
        assert_eq!(
            roots,
            [Root {
                path: "public/tools".into(),
                name: "tools".into()
            }]
        );
        assert_eq!(
            parse_workspace_manifest(text).map(|(_, o)| o),
            Some(Some("private/o".into()))
        );
        let up = "schema = \"opendap.workspace-manifest/v1\"\n[overlay]\npath = \"../o\"\nrepository = \"o/o\"\n";
        assert_eq!(parse_workspace_manifest(up).map(|(_, o)| o), Some(None));
        assert!(parse_manifest("schema = \"opendap.part/v1\"\n").is_none());
        assert!(parse_manifest("not toml [").is_none());
    }

    #[test]
    fn roots_outside_the_workspace_are_dropped() {
        let roots =
            parse_repos("path\trepository\n/etc\to/abs\n../up\to/up\na/../../b\to/mid\nok\to/ok\n");
        assert_eq!(
            roots.iter().map(|r| r.path.as_str()).collect::<Vec<_>>(),
            ["ok"]
        );
    }
}
