//! The rules of `deny.toml`, each seen refusing a deliberate fault (ADR-0181). The advisories are
//! not among them: their database comes from the network.

#[cfg(test)]
mod support;

#[cfg(test)]
mod rust_r30 {
    use std::fs;
    use std::path::{Path, PathBuf};
    use std::process::Command;

    use crate::support::{empty_folder, write_file};

    const DENY_FILE: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/../deny.toml");
    /// Where a project finds the library beside it.
    const BESIDE: &str = "path = \"../library\"";

    fn write_package(folder: &Path, name: &str, version: &str, license: &str, more: &str) {
        let manifest = format!(
            "[package]\nname = \"{name}\"\nversion = \"{version}\"\nedition = \"2024\"\n\
             license = \"{license}\"\npublish = false\n{more}"
        );
        write_file(folder, "Cargo.toml", &manifest);
        write_file(folder, "src/lib.rs", "");
    }

    /// A project under the real `deny.toml`, with these lines as its dependencies.
    fn write_project(folder: &Path, dependencies: &str) {
        let more = format!("[workspace]\n[dependencies]\n{dependencies}");
        write_package(&folder.join("project"), "project", "1.0.0", "MIT", &more);
        fs::copy(DENY_FILE, folder.join("project/deny.toml")).unwrap();
    }

    /// A folder with a library and, beside it, a project that finds it at `source`.
    fn project_using(name: &str, license: &str, source: &str) -> PathBuf {
        let folder = empty_folder(&format!("deny-{name}"));
        write_package(&folder.join("library"), name, "1.0.0", license, "");
        write_project(&folder, &format!("{name} = {{ {source} }}\n"));
        folder
    }

    /// Whether cargo-deny accepts the project, and what it says.
    fn deny(folder: &Path) -> (bool, String) {
        let output = Command::new(env!("CARGO"))
            .args(["deny", "check", "bans", "licenses", "sources"])
            .current_dir(folder.join("project"))
            // The library from Git is downloaded beside the project, not among the machine's own.
            .env("CARGO_HOME", folder.join("cargo-home"))
            .output()
            .unwrap();
        let text = String::from_utf8_lossy(&output.stderr).into_owned();
        (output.status.success(), text)
    }

    #[test]
    fn a_dependency_that_follows_the_rules_passes() {
        let (accepted, text) = deny(&project_using("helper", "MIT", BESIDE));

        assert!(accepted, "{text}");
    }

    #[test]
    fn a_banned_library_is_refused() {
        for name in ["openssl", "openssl-sys", "native-tls"] {
            let (accepted, text) = deny(&project_using(name, "MIT", BESIDE));

            assert!(!accepted, "{name} was accepted");
            assert!(text.contains("error[banned]"), "{text}");
        }
    }

    #[test]
    fn a_second_copy_of_a_library_the_crates_share_is_refused() {
        for name in ["axum", "rustls", "sqlx", "tokio"] {
            let folder = project_using(name, "MIT", BESIDE);
            let (accepted, text) = deny(&folder);
            assert!(accepted, "one copy of {name}: {text}");

            write_package(&folder.join("second"), name, "2.0.0", "MIT", "");
            let second = format!("other = {{ package = \"{name}\", path = \"../second\" }}");
            write_project(&folder, &format!("{name} = {{ {BESIDE} }}\n{second}\n"));
            let (accepted, text) = deny(&folder);
            assert!(!accepted, "two copies of {name} were accepted");
            assert!(text.contains("error[duplicate]"), "{text}");
        }
    }

    #[test]
    fn a_license_outside_the_list_is_refused() {
        let (accepted, text) = deny(&project_using("copyleft", "GPL-3.0-only", BESIDE));

        assert!(!accepted, "the license was accepted");
        assert!(text.contains("error[rejected]"), "{text}");
    }

    #[test]
    fn a_library_from_a_git_repository_is_refused() {
        let url = concat!(
            "git = \"file://",
            env!("CARGO_TARGET_TMPDIR"),
            "/deny-from-git/library\""
        );
        let folder = project_using("from-git", "MIT", url);
        for arguments in [
            "init --quiet",
            "add --all",
            "-c user.name=test -c user.email=test@localhost -c commit.gpgsign=false \
             commit --quiet --message=library",
        ] {
            let status = Command::new("git")
                .args(arguments.split_whitespace())
                .current_dir(folder.join("library"))
                .status()
                .unwrap();
            assert!(status.success(), "git {arguments}");
        }

        let (accepted, text) = deny(&folder);

        assert!(!accepted, "the source was accepted");
        assert!(text.contains("error[source-not-allowed]"), "{text}");
    }
}
