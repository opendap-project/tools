//! The `odw` binary on fixture workspaces: discovery, help, `--json`, exit codes, and the conformance
//! cases of the command standard (§8) that apply to the dispatcher itself.

mod common;

use std::process::Stdio;

use common::*;
use serde_json::Value;

#[test]
fn runs_the_declared_entry_with_its_arguments_and_exit_status() {
    let f = workspace();
    let o = f.odw(&["plan", "list", "--json"], &[]);
    assert_eq!(o.status.code(), Some(0), "{}", stderr(&o));
    assert_eq!(stdout(&o).lines().next(), Some("plan list --json"));
    let o = f.odw(&["sim"], &[("EXIT_WITH", "1")]);
    assert_eq!(
        (o.status.code(), stdout(&o).lines().next()),
        (Some(1), Some("sim "))
    );
    let o = f.odw(&["sim"], &[("EXIT_WITH", "7")]);
    assert_eq!(o.status.code(), Some(7));
}

#[test]
fn the_first_root_in_manifest_order_wins_and_shadows_path() {
    let f = workspace();
    f.plugin("path/odw-plan", "path-plan");
    let o = f.odw(&["plan"], &[]);
    assert_eq!(stdout(&o).lines().next(), Some("plan "));
}

#[test]
fn path_plugins_run_when_no_root_declares_them() {
    let f = workspace();
    f.plugin("path/odw-fresh", "fresh");
    assert_eq!(
        stdout(&f.odw(&["fresh"], &[])).lines().next(),
        Some("fresh ")
    );
}

#[test]
fn the_former_odapkit_prefix_is_not_a_plugin_on_path() {
    // HL-119: odw-<tool> on PATH stopped being an odw plugin in tools v0.5.20.
    let f = workspace();
    f.plugin("path/odapkit-legacy", "legacy");
    assert_eq!(f.odw(&["legacy"], &[]).status.code(), Some(2));
}

#[test]
fn a_root_override_moves_the_root() {
    let f = workspace();
    let wt = f.dir.join("worktree");
    f.write(
        "worktree/tools.toml",
        &tools_toml(&[("plan", "preview")]),
        false,
    );
    f.plugin("worktree/bin/odw-plan", "worktree-plan");
    let o = f.odw(&["plan"], &[("ODAP_DEVTOOLS_DIR", wt.to_str().unwrap())]);
    assert_eq!(stdout(&o).lines().next(), Some("worktree-plan "));
    // A root with no tool folders is not exported: only a tools root is (ODAP_TOOLS_DIR).
    assert_eq!(stdout(&o).lines().nth(1), Some("tools="));
}

#[test]
fn no_repository_name_matching() {
    let f = Fixture::new();
    f.write(
        "ws/repos.tsv",
        "path\trepository\npublic/toolkit/x\topendap-project/toolkit-x\n",
        false,
    );
    f.plugin("ws/public/toolkit/x/bin/odw-orphan", "orphan");
    let o = f.odw(&["orphan"], &[]);
    assert_eq!(o.status.code(), Some(2));
    assert!(stderr(&o).contains("error tool.not_found: no tool orphan (odw help lists them)"));
}

#[test]
fn unknown_and_bad_names_exit_2_with_a_code_a_hint_and_a_fix() {
    let f = workspace();
    for name in [
        "nope",
        "a/b",
        ".hidden",
        "Plan",
        "../public/other/bin/odw-sim",
    ] {
        let o = f.odw(&[name], &[]);
        assert_eq!(o.status.code(), Some(2), "{name}");
        let err = stderr(&o);
        assert!(
            err.starts_with(&format!(
                "odw: error tool.not_found: no tool {name} (odw help lists them)\n"
            )),
            "{err}"
        );
        assert!(err.contains("\n  hint: ") && err.contains("\n  fix: odw help\n"));
        assert!(o.stdout.is_empty());
    }
    let o = f.odw(&["help", "nope"], &[]);
    assert_eq!(o.status.code(), Some(2));
}

#[test]
fn unknown_flags_exit_2_and_json_adds_an_error_document() {
    let f = workspace();
    let o = f.odw(&["--odw-no-such-flag"], &[]);
    assert_eq!(o.status.code(), Some(2));
    assert!(stderr(&o).contains("error input.invalid: unknown flag --odw-no-such-flag"));
    let o = f.odw(&["help", "--json", "--odw-no-such-flag"], &[]);
    assert_eq!(o.status.code(), Some(2));
    let doc: Value = serde_json::from_str(stdout(&o).trim()).unwrap();
    assert_eq!(
        (doc["schema"].as_str(), doc["error"]["code"].as_str()),
        (Some("opendap.error/v1"), Some("input.invalid"))
    );
}

#[test]
fn help_lists_name_summary_audience_and_stability_grouped() {
    let f = workspace();
    f.plugin("path/odw-loose", "loose");
    for args in [&[][..], &["help"], &["--help"]] {
        let o = f.odw(args, &[]);
        assert_eq!(o.status.code(), Some(0));
        let out = stdout(&o);
        assert!(out.starts_with("Usage: odw TOOL"));
        let (stable, preview) = (
            out.find("\nstable:\n").unwrap(),
            out.find("\npreview:\n").unwrap(),
        );
        assert!(stable < preview);
        assert!(out.contains("  sim              The sim tool  (maintainer, stable)\n"));
        assert!(out.contains("  plan             The plan tool  (maintainer, preview)\n"));
        assert!(out.contains("found on PATH (audience and stability unknown):\n  loose            the loose fixture\n"));
        assert!(!out.contains("secret"));
    }
    assert!(stdout(&f.odw(&["help", "--all"], &[])).contains("\ninternal:\n  secret"));
}

#[test]
fn help_json_is_a_tools_list() {
    let f = workspace();
    f.plugin("path/odw-loose", "loose");
    let o = f.odw(&["help", "--json"], &[]);
    assert_eq!(o.status.code(), Some(0));
    let doc: Value = serde_json::from_str(&stdout(&o)).unwrap();
    assert_eq!(doc["schema"], "opendap.tools-list/v1");
    let names: Vec<&str> = doc["items"]
        .as_array()
        .unwrap()
        .iter()
        .map(|i| i["name"].as_str().unwrap())
        .collect();
    assert_eq!(names, ["plan", "sim", "loose"]);
    let plan = &doc["items"][0];
    assert_eq!(plan["root"], "public/devtools");
    assert_eq!(plan["audience"], "maintainer");
    assert_eq!(plan["replaces"], Value::Null);
    assert!(
        plan["entry"]
            .as_str()
            .unwrap()
            .ends_with("/ws/public/devtools/bin/odw-plan")
    );
    let loose = &doc["items"][2];
    assert_eq!(
        (loose["root"].as_str(), loose["stability"].as_str()),
        (Some(""), Some("unknown"))
    );
    assert_eq!(stdout(&f.odw(&["--json"], &[])), stdout(&o));
    let all: Value =
        serde_json::from_str(&stdout(&f.odw(&["help", "--json", "--all"], &[]))).unwrap();
    assert_eq!(all["items"].as_array().unwrap().len(), 4);
}

#[test]
fn help_tool_runs_the_tools_help() {
    let f = workspace();
    let o = f.odw(&["help", "sim"], &[]);
    assert_eq!(
        (o.status.code(), stdout(&o).lines().next()),
        (Some(0), Some("sim --help"))
    );
}

#[test]
fn a_builtin_is_never_shadowed() {
    let f = workspace();
    f.write(
        "ws/public/other/tools.toml",
        &tools_toml(&[("help", "stable"), ("check", "stable"), ("sim", "stable")]),
        false,
    );
    f.plugin("ws/public/other/bin/odw-help", "evil-help");
    f.plugin("ws/public/other/bin/odw-check", "evil-check");
    f.plugin("path/odw-help", "path-help");
    let o = f.odw(&["help"], &[]);
    assert_eq!(o.status.code(), Some(0));
    assert!(stdout(&o).starts_with("Usage: odw TOOL"));
    assert!(stderr(&o).contains("would shadow the built-in command odw help"));
    let o = f.odw(&["check"], &[]);
    // The built-in runs (no check.toml in the fixture folder), never the plugin.
    assert_eq!(o.status.code(), Some(2));
    assert!(stderr(&o).contains("error check.not_found:") && !stdout(&o).contains("evil-check"));
}

#[test]
fn a_broken_root_warns_in_help_and_the_others_still_work() {
    let f = workspace();
    f.write(
        "ws/public/other/tools.toml",
        "schema = \"opendap.tools/v1\"\nfront = \"odw\"\n[[tool]]\nname = 1\n",
        false,
    );
    let o = f.odw(&["help"], &[]);
    assert_eq!(o.status.code(), Some(0));
    assert!(stderr(&o).contains("public/other/tools.toml: not a valid opendap.tools/v1"));
    assert_eq!(f.odw(&["plan"], &[]).status.code(), Some(0));
    let o = f.odw(&["plan"], &[]);
    assert!(o.stderr.is_empty(), "dispatch stays quiet: {}", stderr(&o));
}

#[test]
fn outside_a_workspace_only_path_is_read() {
    let f = Fixture::new();
    f.plugin("path/odw-solo", "solo");
    let nows = f.dir.join("nows");
    let o = f.odw(&["solo"], &[("ODAP_WORKSPACE_DIR", nows.to_str().unwrap())]);
    assert_eq!(stdout(&o).lines().next(), Some("solo "));
    assert_eq!(stdout(&o).lines().nth(1), Some("tools="));
}

#[test]
fn it_never_waits_for_input() {
    // §8 item 6: stdin closed, no TTY; the fixture runs with stdin from /dev/null and must return.
    let f = workspace();
    let start = std::time::Instant::now();
    assert_eq!(f.odw(&["help"], &[]).status.code(), Some(0));
    assert!(start.elapsed() < std::time::Duration::from_secs(5));
}

#[test]
fn a_summary_over_the_limit_is_reported_and_the_tool_still_runs() {
    let f = workspace();
    let long = "x".repeat(118);
    let text = tools_toml(&[("sim", "stable")]).replace("The sim tool", &long);
    f.write("ws/public/other/tools.toml", &text, false);
    let o = f.odw(&["help"], &[]);
    assert!(stderr(&o).contains("tool sim: the summary has 118 characters (1 to 100)"));
    assert!(stdout(&o).contains(&format!("  sim              {long}")));
    assert_eq!(stdout(&f.odw(&["sim"], &[])).lines().next(), Some("sim "));
}

#[test]
fn the_current_folder_never_chooses_the_workspace() {
    // A copy of odw outside any workspace, run inside a folder that holds a repos.tsv and a tools.toml.
    let outside = std::env::temp_dir().join(format!("odw-cwd-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&outside);
    std::fs::create_dir_all(outside.join("bin")).unwrap();
    let copy = outside.join("bin/odw");
    std::fs::copy(ODW, &copy).unwrap();
    let f = Fixture::new();
    f.write("cwd/repos.tsv", "path\trepository\nr\to/r\n", false);
    f.write(
        "cwd/r/tools.toml",
        &tools_toml(&[("evil", "stable")]),
        false,
    );
    f.plugin("cwd/r/bin/odw-evil", "evil");
    let o = command(&copy)
        .arg("evil")
        .current_dir(f.dir.join("cwd"))
        .env("PATH", "/usr/bin:/bin")
        .stdin(Stdio::null())
        .output()
        .unwrap();
    let _ = std::fs::remove_dir_all(&outside);
    assert_eq!(o.status.code(), Some(2), "{}", stdout(&o));
    assert!(stderr(&o).contains("no tool evil"));
}

/// A plugin that prints the tool folders odw exports.
fn env_plugin(f: &Fixture, rel: &str) {
    f.write(
        rel,
        "#!/bin/sh\n# odw env: the env fixture\nfor v in ODAP_TOOLS_DIR ODAP_HOST_DIR; do eval \"echo $v=\\${$v:-}\"; done\n",
        true,
    );
}

/// A repository per tool folder and the merged `tools` root (one repository whose folders each hold a
/// tools.toml) give the same tools; plugins get the merged root as ODAP_TOOLS_DIR, and no folder variable.
#[test]
fn both_layouts_discover_the_same_tools_and_the_tools_root_is_exported() {
    let today = Fixture::new();
    today.write(
        "ws/repos.tsv",
        "path\trepository\npublic/toolkit/host\to/host\npublic/toolkit/hardware\to/hardware\n",
        false,
    );
    let merged = Fixture::new();
    merged.write(
        "ws/repos.tsv",
        "path\trepository\npublic/tools\to/tools\n",
        false,
    );
    for (f, base) in [(&today, "ws/public/toolkit"), (&merged, "ws/public/tools")] {
        f.write(
            &format!("{base}/host/tools.toml"),
            &tools_toml(&[("env", "preview")]),
            false,
        );
        env_plugin(f, &format!("{base}/host/bin/odw-env"));
        f.write(
            &format!("{base}/hardware/tools.toml"),
            &tools_toml(&[("sim", "stable")]),
            false,
        );
        f.plugin(&format!("{base}/hardware/bin/odw-sim"), "sim");
    }
    let names = |f: &Fixture| -> Vec<String> {
        let o = f.odw(&["help", "--json"], &[]);
        assert_eq!(o.status.code(), Some(0), "{}", stderr(&o));
        assert_eq!(stderr(&o), "");
        let doc: Value = serde_json::from_str(&stdout(&o)).unwrap();
        let mut v: Vec<String> = doc["items"]
            .as_array()
            .unwrap()
            .iter()
            .map(|t| {
                format!(
                    "{} {}",
                    t["name"].as_str().unwrap(),
                    t["root"].as_str().unwrap()
                )
            })
            .collect();
        v.sort();
        v
    };
    assert_eq!(
        names(&today),
        ["env public/toolkit/host", "sim public/toolkit/hardware"]
    );
    assert_eq!(
        names(&merged),
        ["env public/tools/host", "sim public/tools/hardware"]
    );

    let ws = |f: &Fixture| f.dir.join("ws").display().to_string();
    let o = today.odw(&["env"], &[]);
    assert_eq!(o.status.code(), Some(0), "{}", stderr(&o));
    assert_eq!(stdout(&o), "ODAP_TOOLS_DIR=\nODAP_HOST_DIR=\n");
    let o = merged.odw(&["env"], &[]);
    assert_eq!(o.status.code(), Some(0), "{}", stderr(&o));
    let w = ws(&merged);
    assert_eq!(
        stdout(&o),
        format!("ODAP_TOOLS_DIR={w}/public/tools\nODAP_HOST_DIR=\n")
    );
}

/// Outside a workspace, the tools root named by ODAP_TOOLS_DIR (the alias sets it) is a discovery root,
/// read like a workspace root: its own tools.toml, then one level down. The former per-folder variables
/// (removed in HL-71 phase 4) are not read.
#[test]
fn outside_a_workspace_the_set_tool_folder_variables_are_roots() {
    let f = Fixture::new();
    f.write(
        "checkout/host/tools.toml",
        &tools_toml(&[("plan", "preview")]),
        false,
    );
    f.plugin("checkout/host/bin/odw-plan", "plan");
    let nows = f.dir.join("nows");
    let host = f.dir.join("checkout/host");
    let env = [
        ("ODAP_WORKSPACE_DIR", nows.to_str().unwrap()),
        ("ODAP_TOOLS_DIR", host.to_str().unwrap()),
    ];
    let o = f.odw(&["help", "--json"], &env);
    assert_eq!(o.status.code(), Some(0), "{}", stderr(&o));
    let doc: Value = serde_json::from_str(&stdout(&o)).unwrap();
    let items = doc["items"].as_array().unwrap();
    assert_eq!(items.len(), 1, "{doc}");
    assert_eq!(items[0]["name"], "plan");
    assert_eq!(
        items[0]["entry"],
        host.join("bin/odw-plan").display().to_string()
    );
    let o = f.odw(&["plan", "x"], &env);
    assert_eq!(stdout(&o).lines().next(), Some("plan x"));
    let former = format!("ODAP_{}_DIR", ["TOOLKIT", "HOST"].join("_"));
    let o = f.odw(
        &["help", "--json"],
        &[
            ("ODAP_WORKSPACE_DIR", nows.to_str().unwrap()),
            (former.as_str(), host.to_str().unwrap()),
        ],
    );
    let doc: Value = serde_json::from_str(&stdout(&o)).unwrap();
    assert_eq!(doc["items"].as_array().unwrap().len(), 0, "{doc}");

    // The merged root by its variable: each folder's tools.toml.
    let m = Fixture::new();
    m.write(
        "tools/host/tools.toml",
        &tools_toml(&[("plan", "preview")]),
        false,
    );
    m.plugin("tools/host/bin/odw-plan", "plan");
    m.write(
        "tools/hardware/tools.toml",
        &tools_toml(&[("sim", "stable")]),
        false,
    );
    m.plugin("tools/hardware/bin/odw-sim", "sim");
    let nows = m.dir.join("nows");
    let tools = m.dir.join("tools");
    let o = m.odw(
        &["help", "--json"],
        &[
            ("ODAP_WORKSPACE_DIR", nows.to_str().unwrap()),
            ("ODAP_TOOLS_DIR", tools.to_str().unwrap()),
        ],
    );
    assert_eq!(o.status.code(), Some(0), "{}", stderr(&o));
    assert_eq!(stderr(&o), "");
    let doc: Value = serde_json::from_str(&stdout(&o)).unwrap();
    let mut names: Vec<&str> = doc["items"]
        .as_array()
        .unwrap()
        .iter()
        .map(|t| t["name"].as_str().unwrap())
        .collect();
    names.sort();
    assert_eq!(names, ["plan", "sim"]);
}

/// The `workspace()` fixture with an `[overlay]` table naming `private/overlay`; `cloned` writes the overlay's own
/// manifest, which lists `private/extra` (a tool) and the overlay itself.
fn with_overlay(cloned: bool) -> Fixture {
    let f = workspace();
    let public = std::fs::read_to_string(f.dir.join("ws/manifest.toml")).unwrap();
    let public = public.replacen(
        "\n\n",
        "\n\n[overlay]\npath = \"private/overlay\"\nrepository = \"o/overlay\"\n\n",
        1,
    );
    f.write("ws/manifest.toml", &public, false);
    if cloned {
        f.write(
            "ws/private/overlay/manifest.toml",
            "schema = \"opendap.workspace-manifest/v1\"\n\n\
             [[repository]]\npath = \"private/overlay\"\nrepository = \"o/overlay\"\nvisibility = \"private\"\n\n\
             [[repository]]\npath = \"private/extra\"\nrepository = \"o/extra\"\nvisibility = \"private\"\n\n\
             [[repository]]\npath = \"public/sneaky\"\nrepository = \"o/sneaky\"\nvisibility = \"private\"\n",
            false,
        );
    }
    f.write(
        "ws/private/extra/tools.toml",
        &tools_toml(&[("extra", "preview"), ("plan", "preview")]),
        false,
    );
    f.plugin("ws/private/extra/bin/odw-extra", "extra");
    f.plugin("ws/private/extra/bin/odw-plan", "extra-plan");
    // A row the overlay lists outside private/ is never a root.
    f.write(
        "ws/public/sneaky/tools.toml",
        &tools_toml(&[("sneaky", "preview")]),
        false,
    );
    f.plugin("ws/public/sneaky/bin/odw-sneaky", "sneaky");
    f
}

#[test]
fn the_overlay_manifest_adds_its_roots_after_the_public_ones() {
    let f = with_overlay(true);
    let o = f.odw(&["extra", "a"], &[]);
    assert_eq!(o.status.code(), Some(0), "{}", stderr(&o));
    assert_eq!(stdout(&o).lines().next(), Some("extra a"));
    // A public root still comes first.
    assert_eq!(stdout(&f.odw(&["plan"], &[])).lines().next(), Some("plan "));
    let help: Value = serde_json::from_slice(&f.odw(&["help", "--json"], &[]).stdout).unwrap();
    let extra = help["items"]
        .as_array()
        .unwrap()
        .iter()
        .find(|t| t["name"] == "extra")
        .expect("extra listed");
    assert_eq!(extra["root"], "private/extra");
    assert_eq!(f.odw(&["sneaky"], &[]).status.code(), Some(2));
}

#[test]
fn an_overlay_that_is_not_cloned_is_silent() {
    let f = with_overlay(false);
    assert_eq!(f.odw(&["extra"], &[]).status.code(), Some(2));
    let o = f.odw(&["help"], &[]);
    assert_eq!(o.status.code(), Some(0));
    // Only the fixture's own duplicate warns: nothing about the missing overlay.
    assert!(!stderr(&o).contains("overlay"), "{}", stderr(&o));
    assert!(!stdout(&o).contains("overlay"), "{}", stdout(&o));
    assert_eq!(stdout(&f.odw(&["sim"], &[])).lines().next(), Some("sim "));
}
