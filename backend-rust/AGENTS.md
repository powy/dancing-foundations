# backend-rust/AGENTS.md

Rules specific to the Rust backend, an alternative to `backend/` that respects the same contract (`docs/specs/RUST-rust-backend.md`, ADR-0123, ADR-0125). The root [AGENTS.md](../AGENTS.md) comes first: its rules and the documents it points to apply here too.

**What is built:** the workspace, its toolchain, its lints and its dependency rules. The `core` crate is empty, and there is no program to run yet.

**Not built, though the records ask for it:** the rule that only adapter crates list `reqwest` (ADR-0178), with the first adapter; `missing_docs` on `auth` and `platform/*`, with the first of them; the exemption of `core` from the banned calls, with its clock and identifiers; the ticket of a `TODO` in a `.rs` file, the cache of the CI jobs and Cargo's `min-publish-age` (ADR-0181); CodeQL on Rust (question RUST-Q14 of the spec).

## Commands

Run them from the repository root, through `mise`. They need a C toolchain on the machine (`cc`: the package `build-essential` on Debian and Ubuntu), because Rust uses the system's linker.

| Command | Does |
| --- | --- |
| `mise run setup:rust` | Install Rust, cargo-deny and cargo-nextest at their pinned versions, and download the crates; `mise run setup` does not |
| `mise run lint:rust` | Check the format, Clippy with every warning as an error, and cargo-deny (needs the network) |
| `mise run test:rust` | The tests, with cargo-nextest |

The setting `BACKEND` and the shared tasks (`dev`, `migrate`, `e2e`…) do not know this backend yet.

## Structure

One crate per module; its folder gives its level (ADR-0178). A crate uses only what is below it:

| Folder | May use |
| --- | --- |
| `crates/core` (package `app-core`) | no crate of the workspace |
| `crates/auth` | no crate of the workspace |
| `crates/platform/<name>` | `core`, `platform/*`; `platform/operators` also `auth` |
| `crates/features/<name>` | `core`, `platform/*`; never another feature |
| `crates/workflows` | `core`, `platform/*`, `features/*` |
| `crates/app` | every crate above |
| `tests` | every crate |

A new crate is added to `members` in `Cargo.toml`, writes `[lints] workspace = true`, and has a correction with its license in `osv-scanner.toml`, as the others.

## Rules

- **Rust's version** is in `rust-toolchain.toml`, repeated in `rust-version` of `Cargo.toml`; the versions of the Cargo tools are in `mise.toml` of this folder.
- **Banned calls** (environment, clock, identifiers, `thread::sleep`) are in `clippy.toml`; a rule added there or in `[workspace.lints]` comes with its deliberate fault in `tests/lint_rules.rs`.
- **Dependencies** follow `deny.toml`: its licenses are ADR-0094's list, crates come from crates.io only, TLS is rustls. It holds no exception; the first one brings the check of its date (ADR-0078).
- **Test names:** a test of a requirement or of a `CASE-` identifier is in a module of that name, `rust_r28` for `RUST-R28` (ADR-0180).
