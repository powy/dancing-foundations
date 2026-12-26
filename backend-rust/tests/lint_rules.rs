//! The lint rules a decision record asks for, each seen failing on a deliberate fault
//! (ADR-0178, ADR-0179, ADR-0181): a rule that stops reporting fails here.

#[cfg(test)]
mod support;

#[cfg(test)]
mod rust_r29 {
    use std::collections::BTreeMap;
    use std::fmt::Write;
    use std::fs;
    use std::path::Path;
    use std::process::Command;

    use serde_json::Value;

    use crate::support::{empty_folder, write_file};

    const WORKSPACE: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/..");

    /// A file name, its code, and the lint that must report it.
    const FAULTS: &[(&str, &str, &str)] = &[
        (
            "unsafe_code",
            "pub(crate) fn f() { unsafe { std::hint::unreachable_unchecked() } }",
            "unsafe_code",
        ),
        ("public_but_unreachable", "pub fn f() {}", "unreachable_pub"),
        (
            "pedantic",
            "pub(crate) fn f(n: i64) -> i32 { n as i32 }",
            "clippy::cast_possible_truncation",
        ),
        (
            "unwrap",
            "pub(crate) fn f(n: Option<u8>) -> u8 { n.unwrap() }",
            "clippy::unwrap_used",
        ),
        (
            "expect",
            "pub(crate) fn f(n: Option<u8>) -> u8 { n.expect(\"a number\") }",
            "clippy::expect_used",
        ),
        (
            "panics",
            "pub(crate) fn f() { panic!(\"stop\") }",
            "clippy::panic",
        ),
        ("todos", "pub(crate) fn f() { todo!() }", "clippy::todo"),
        (
            "unimplemented",
            "pub(crate) fn f() { unimplemented!() }",
            "clippy::unimplemented",
        ),
        (
            "print",
            "pub(crate) fn f() { println!(\"text\"); }",
            "clippy::print_stdout",
        ),
        (
            "print_error",
            "pub(crate) fn f() { eprintln!(\"text\"); }",
            "clippy::print_stderr",
        ),
        (
            "debug_print",
            "pub(crate) fn f() { dbg!(); }",
            "clippy::dbg_macro",
        ),
        (
            "wildcard_arm",
            "pub(crate) enum Outcome { Done, Refused, Unknown }\n\
             pub(crate) fn f(o: &Outcome) -> u8 { match o { Outcome::Done => 1, _ => 2 } }",
            "clippy::wildcard_enum_match_arm",
        ),
        (
            "wildcard_arm_for_one_variant",
            "pub(crate) enum Outcome { Done, Refused }\n\
             pub(crate) fn f(o: &Outcome) -> u8 { match o { Outcome::Done => 1, _ => 2 } }",
            "clippy::match_wildcard_for_single_variants",
        ),
        (
            "lock_across_await",
            "pub(crate) async fn f(m: &std::sync::Mutex<u8>) {\n\
             if let Ok(guard) = m.lock() { std::future::ready(()).await; drop(guard); } }",
            "clippy::await_holding_lock",
        ),
        (
            "environment",
            "pub(crate) fn f() -> bool { std::env::var(\"A\").is_ok() }",
            BANNED,
        ),
        (
            "environment_os",
            "pub(crate) fn f() -> bool { std::env::var_os(\"A\").is_some() }",
            BANNED,
        ),
        (
            "environment_all",
            "pub(crate) fn f() -> usize { std::env::vars().count() }",
            BANNED,
        ),
        (
            "environment_all_os",
            "pub(crate) fn f() -> usize { std::env::vars_os().count() }",
            BANNED,
        ),
        (
            "system_clock",
            "pub(crate) fn f() -> std::time::SystemTime { std::time::SystemTime::now() }",
            BANNED,
        ),
        (
            "instant_clock",
            "pub(crate) fn f() -> std::time::Instant { std::time::Instant::now() }",
            BANNED,
        ),
        (
            "date_clock",
            "pub(crate) fn f() { chrono::Utc::now(); }",
            BANNED,
        ),
        (
            "local_date_clock",
            "pub(crate) fn f() { chrono::Local::now(); }",
            BANNED,
        ),
        (
            "random_identifier",
            "pub(crate) fn f() { uuid::Uuid::new_v4(); }",
            BANNED,
        ),
        (
            "ordered_identifier",
            "pub(crate) fn f() { uuid::Uuid::now_v7(); }",
            BANNED,
        ),
        (
            "thread_sleep",
            "pub(crate) fn f(d: std::time::Duration) { std::thread::sleep(d); }",
            BANNED,
        ),
        (
            "path_extractor",
            "pub(crate) fn f(_: &axum::extract::Path) {}",
            "clippy::disallowed_types",
        ),
    ];
    const BANNED: &str = "clippy::disallowed_methods";

    /// Code no rule may report: a test may stop on what it did not expect.
    const CLEAN: &str = "#[test]\nfn f() { let n = \"1\".parse::<u8>(); \
        let Ok(m) = n.clone() else { panic!(\"not a number\") }; \
        assert_eq!(n.clone().unwrap(), m); assert_eq!(n.expect(\"a number\"), m); }";

    /// The libraries the bans name, reduced to what is banned: this workspace is built
    /// with no network.
    const STUBS: &[(&str, &str)] = &[
        ("axum", "pub mod extract { pub struct Path; }"),
        (
            "chrono",
            "pub struct Utc; impl Utc { pub fn now() {} }\npub struct Local; impl Local { pub fn now() {} }",
        ),
        (
            "uuid",
            "pub struct Uuid; impl Uuid { pub fn new_v4() {} pub fn now_v7() {} }",
        ),
    ];

    /// A workspace with the lint configuration of the real one, and the faults as its only code.
    fn write_faulty_workspace(folder: &Path) {
        let manifest = fs::read_to_string(Path::new(WORKSPACE).join("Cargo.toml")).unwrap();
        let (before, after) = manifest.split_once("members = [").unwrap();
        let (_, after) = after.split_once(']').unwrap();
        write_file(
            folder,
            "Cargo.toml",
            &format!("{before}members = [\"faults\"]{after}"),
        );
        fs::copy(
            Path::new(WORKSPACE).join("clippy.toml"),
            folder.join("clippy.toml"),
        )
        .unwrap();

        let package = "edition = \"2024\"\nversion = \"0.0.0\"\n";
        let mut dependencies = String::new();
        for (name, code) in STUBS {
            write_file(
                folder,
                &format!("stubs/{name}/Cargo.toml"),
                &format!("[package]\nname = \"{name}\"\n{package}"),
            );
            write_file(folder, &format!("stubs/{name}/src/lib.rs"), code);
            writeln!(dependencies, "{name} = {{ path = \"../stubs/{name}\" }}").unwrap();
        }
        write_file(
            folder,
            "faults/Cargo.toml",
            &format!(
                "[package]\nname = \"faults\"\n{package}[lints]\nworkspace = true\n[dependencies]\n{dependencies}"
            ),
        );
        let mut modules = String::from("#![allow(dead_code)]\nmod clean;\n");
        write_file(folder, "faults/src/clean.rs", CLEAN);
        for (name, code, _) in FAULTS {
            write_file(folder, &format!("faults/src/{name}.rs"), code);
            writeln!(modules, "mod {name};").unwrap();
        }
        write_file(folder, "faults/src/lib.rs", &modules);
    }

    /// The lints Clippy reports, by file name.
    fn reported_lints(clippy_output: &str) -> BTreeMap<String, Vec<String>> {
        let mut reported = BTreeMap::<String, Vec<String>>::new();
        for line in clippy_output.lines() {
            let message: Value = serde_json::from_str(line).unwrap();
            let Some(lint) = message["message"]["code"]["code"].as_str() else {
                continue;
            };
            let file = message["message"]["spans"][0]["file_name"]
                .as_str()
                .unwrap();
            let name = Path::new(file).file_stem().unwrap().to_string_lossy();
            let lints = reported.entry(name.into_owned()).or_default();
            // The library is checked twice, alone and with its tests.
            if !lints.iter().any(|known| known == lint) {
                lints.push(lint.to_owned());
            }
        }
        reported
    }

    /// What a `clippy.toml` says, one line per setting or banned call, without the comments.
    fn rules_of(file: &str) -> Vec<String> {
        fs::read_to_string(Path::new(WORKSPACE).join(file))
            .unwrap()
            .lines()
            .filter(|line| !line.is_empty() && !line.starts_with('#'))
            .map(str::to_owned)
            .collect()
    }

    /// The file of `core` replaces the workspace's, so a rule left out of it is lost there.
    #[test]
    fn core_may_only_call_the_environment_the_clock_and_the_identifiers() {
        let core_rules = rules_of("crates/core/clippy.toml");
        let lifted: Vec<_> = rules_of("clippy.toml")
            .into_iter()
            .filter(|rule| !core_rules.contains(rule))
            .collect();

        assert_eq!(lifted.len(), 10, "{lifted:#?}");
        for rule in lifted {
            assert!(
                ["\"std::env::", "\"std::time::", "\"chrono::", "\"uuid::"]
                    .iter()
                    .any(|allowed| rule.contains(allowed)),
                "{rule}"
            );
        }
    }

    #[test]
    fn each_fault_is_reported_by_its_rule_and_no_other() {
        let folder = empty_folder("faulty-workspace");
        write_faulty_workspace(&folder);

        let output = Command::new(env!("CARGO"))
            .args([
                "clippy",
                "--package=faults",
                "--all-targets",
                "--offline",
                "--message-format=json",
            ])
            .args(["--", "--deny=warnings"])
            .current_dir(&folder)
            .env("CARGO_TARGET_DIR", folder.join("target"))
            .output()
            .unwrap();

        assert!(!output.status.success(), "Clippy accepted the faults");
        let expected: BTreeMap<_, _> = FAULTS
            .iter()
            .map(|(name, _, lint)| ((*name).to_owned(), vec![(*lint).to_owned()]))
            .collect();
        let errors = String::from_utf8_lossy(&output.stderr);
        assert_eq!(
            reported_lints(&String::from_utf8_lossy(&output.stdout)),
            expected,
            "{errors}"
        );
    }
}
