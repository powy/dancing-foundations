//! Which crate may depend on which (ADR-0178, rules 1 and 2). Cargo refuses what a manifest does
//! not declare; these tests refuse a manifest that declares what it may not.

#[cfg(test)]
mod support;

#[cfg(test)]
mod rust_r28 {
    use std::path::Path;
    use std::process::Command;

    use serde_json::{Value, json};

    use crate::support::{empty_folder, write_file};

    const WORKSPACE: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/..");

    /// The place of a crate in the levels, given by its folder.
    #[derive(Clone, Copy, PartialEq)]
    enum Place<'a> {
        Core,
        Auth,
        Platform(&'a str),
        Feature(&'a str),
        Workflows,
        App,
        Tests,
    }

    fn place_of(folder: &str) -> Option<Place<'_>> {
        match folder.split('/').collect::<Vec<_>>().as_slice() {
            ["crates", "core"] => Some(Place::Core),
            ["crates", "auth"] => Some(Place::Auth),
            ["crates", "platform", name] => Some(Place::Platform(name)),
            ["crates", "features", name] => Some(Place::Feature(name)),
            ["crates", "workflows"] => Some(Place::Workflows),
            ["crates", "app"] => Some(Place::App),
            ["tests"] => Some(Place::Tests),
            _ => None,
        }
    }

    fn may_use(owner: Place, dependency: Place) -> bool {
        match owner {
            Place::Core | Place::Auth => false,
            Place::Platform("operators") if dependency == Place::Auth => true,
            Place::Platform(_) | Place::Feature(_) => {
                matches!(dependency, Place::Core | Place::Platform(_))
            }
            Place::Workflows => {
                matches!(
                    dependency,
                    Place::Core | Place::Platform(_) | Place::Feature(_)
                )
            }
            Place::App => dependency != Place::Tests,
            Place::Tests => true,
        }
    }

    /// What `cargo metadata` shows against the rules, one line per fault.
    fn faults(metadata: &Value) -> Vec<String> {
        let root = format!("{}/", text(&metadata["workspace_root"]));
        let folder_of = |path: &str| path.strip_prefix(&root).unwrap_or(path).to_owned();
        let mut faults = Vec::new();
        for package in list(&metadata["packages"]) {
            let manifest = folder_of(text(&package["manifest_path"]));
            let owner = manifest.trim_end_matches("/Cargo.toml");
            let Some(owner_place) = place_of(owner) else {
                faults.push(format!("{owner} is in no level"));
                continue;
            };
            // A dependency has a path when it is a crate of the repository, whatever its kind.
            for path in list(&package["dependencies"])
                .iter()
                .filter_map(|declared| declared["path"].as_str())
            {
                let dependency = folder_of(path);
                if !place_of(&dependency)
                    .is_some_and(|dependency_place| may_use(owner_place, dependency_place))
                {
                    faults.push(format!("{owner} may not use {dependency}"));
                }
            }
        }
        faults
    }

    fn text(value: &Value) -> &str {
        value.as_str().unwrap_or_default()
    }

    fn list(value: &Value) -> &[Value] {
        value.as_array().map_or(&[], Vec::as_slice)
    }

    /// What Cargo reads in the manifests of the workspace of this folder.
    fn metadata_in(workspace: &Path) -> Value {
        let output = Command::new(env!("CARGO"))
            .args(["metadata", "--no-deps", "--format-version=1"])
            .current_dir(workspace)
            .output()
            .unwrap();
        serde_json::from_slice(&output.stdout).unwrap()
    }

    /// The metadata of a workspace where the crate in `owner` depends on the one in `dependency`.
    fn metadata_of(owner: &str, dependency: &str) -> Value {
        json!({
            "workspace_root": "/repository",
            "packages": [{
                "manifest_path": format!("/repository/{owner}/Cargo.toml"),
                "dependencies": [
                    {"name": "serde_json", "path": null},
                    {"name": "other", "path": format!("/repository/{dependency}")},
                ],
            }],
        })
    }

    #[test]
    fn the_workspace_respects_the_levels() {
        let metadata = metadata_in(Path::new(WORKSPACE));

        assert!(list(&metadata["packages"]).len() >= 2, "{metadata}");
        assert_eq!(faults(&metadata), Vec::<String>::new());
    }

    #[test]
    fn a_crate_may_use_the_levels_below_it() {
        for (owner, dependency) in [
            ("crates/platform/files", "crates/core"),
            ("crates/platform/files", "crates/platform/tasks"),
            ("crates/platform/operators", "crates/auth"),
            ("crates/features/items", "crates/core"),
            ("crates/features/items", "crates/platform/files"),
            ("crates/workflows", "crates/features/items"),
            ("crates/app", "crates/workflows"),
            ("crates/app", "crates/auth"),
            ("tests", "crates/app"),
        ] {
            let faults = faults(&metadata_of(owner, dependency));
            assert_eq!(faults, Vec::<String>::new(), "{owner} uses {dependency}");
        }
    }

    #[test]
    fn a_manifest_that_breaks_the_levels_is_refused() {
        for (owner, dependency) in [
            ("crates/core", "crates/platform/files"),
            ("crates/core", "crates/auth"),
            ("crates/auth", "crates/core"),
            ("crates/platform/files", "crates/features/items"),
            ("crates/platform/files", "crates/auth"),
            ("crates/features/items", "crates/features/billing"),
            ("crates/features/items", "crates/auth"),
            ("crates/features/items", "crates/workflows"),
            ("crates/workflows", "crates/app"),
            ("crates/workflows", "crates/auth"),
            ("crates/app", "tests"),
            ("crates/app", "elsewhere"),
        ] {
            let expected = format!("{owner} may not use {dependency}");
            assert_eq!(faults(&metadata_of(owner, dependency)), [expected]);
        }
    }

    /// The same refusal on manifests Cargo reads, for a dependency inherited and used by tests only.
    #[test]
    fn a_feature_whose_manifest_names_another_is_refused() {
        let folder = empty_folder("faulty-boundaries");
        write_file(
            &folder,
            "Cargo.toml",
            "[workspace]\nresolver = \"3\"\nmembers = [\"crates/features/*\"]\n\
             [workspace.dependencies]\nbilling = { path = \"crates/features/billing\" }\n",
        );
        for (name, dependencies) in [
            ("billing", ""),
            ("items", "[dev-dependencies]\nbilling.workspace = true\n"),
        ] {
            let manifest =
                format!("[package]\nname = \"{name}\"\nedition = \"2024\"\n{dependencies}");
            let crate_folder = folder.join("crates/features").join(name);
            write_file(&crate_folder, "Cargo.toml", &manifest);
            write_file(&crate_folder, "src/lib.rs", "");
        }

        assert_eq!(
            faults(&metadata_in(&folder)),
            ["crates/features/items may not use crates/features/billing"]
        );
    }

    #[test]
    fn a_crate_outside_the_levels_is_refused() {
        let faults = faults(&metadata_of("crates/helpers", "crates/core"));

        assert_eq!(faults, ["crates/helpers is in no level"]);
    }
}
