# build(backend-rust): add the Rust workspace, its lints and its CI jobs

- **Task ID:** 2026-12-25-1256Z_none_rust-workspace
- **Spec / slice:** docs/specs/RUST-rust-backend.md, slice RUST-S0b (part: the Rust workspace, with its toolchain, its lints, its dependency rules and its CI jobs)
- **Ticket:** none
- **PR:** none yet · Stack: 2 of 86 on docs/rust-spec-documents, base docs/rust-spec-documents
- **Feature flag:** none

## Context
This is mostly scaffolding: `backend-rust/` holds a workspace, an empty `core` crate and the tests of its own rules; no program runs yet. It covers the crate boundaries (RUST-R28), the lints and banned calls (RUST-R29), the dependency rules without the image scan (RUST-R30), and the tasks `setup:rust`, `lint:rust` and `test:rust` of RUST-R31. The rest of the slice comes in later changes.

What deserves the most attention: the banned calls in `clippy.toml`, the levels in `tests/boundaries.rs`, and RUST-Q14 on CodeQL.

## Decisions made during the work
- To confirm: CodeQL does not analyze Rust yet (RUST-Q14).
  Its analysis compiles and runs `build.rs` scripts, the dependencies' included, and ADR-0095 lets no code run in the job that may write. Recommended: a read-only job analyzes, a second one that runs no code sends the results. Alternative: accept the risk in ADR-0095.
- To confirm: a C toolchain (`cc`) is a prerequisite that mise does not install (RUST-D51), and RUST-R31 now says so.
  `setup:rust` stops with the name of the package when it is missing. Alternative: a linker pinned by mise, a tool no record covers.
- To confirm: `Unicode-3.0` joins the accepted licenses of ADR-0094.
  `unicode-ident`, which comes with serde, needs it, and ADR-0094 and ADR-0181 planned the addition with the first Rust lockfile. Alternative: an exception with an expiry date.
- To confirm: the Rust tasks are separate, and `setup`, `lint` and `test` do not call them.
  The setting `BACKEND`, which would choose between backends, is not on this branch. Alternative: ask every developer to install Rust.
- To confirm: the crate in `crates/core` is the package `app-core` (RUST-D52), because a dependency named `core` hides Rust's own library.
- To confirm: a second version of a crate is refused for `axum`, `rustls`, `sqlx` and `tokio` only.
  ADR-0181 asks for it on the core crates without naming them. Alternative: refuse every duplicate, which small shared crates often break.
- To confirm: the CI jobs have no cache yet; there are few crates to compile. Alternative: add the cache of ADR-0181 now.

## Findings
- Cargo warns about a crate with no `[lints]` table, but not about an empty one or one of its own. A test in `scripts/` reads every manifest to close that gap.
- cargo-deny cannot leave known vulnerabilities to OSV-Scanner: both fail on one, so an exception must be written for both.

## Open points
- `min-publish-age` (ADR-0181) is not configured: whether Rust 1.100.1 offers it as a stable setting was not confirmed. Until then, `cargo update` run by hand can lock a release that Renovate would still hold back.
- Two runs of the Rust tests at the same time in one checkout share their fixture folders and can disturb each other.
- The hooks need the Rust toolchain on any commit that holds `.rs` files, a merge of `main` included.
- `core` gets its exemption from the banned calls with its clock and its identifiers. The lints `disallowed_types` and `disallowed_macros` of ADR-0181 are left out until something is banned.
- `backend-rust/AGENTS.md` lists the other rules that wait for the crate they concern.

## How to check
- `mise run setup:rust`, then `mise run lint:rust` and `mise run test:rust` (they need `cc` and the network).
- Write `std::env::var("X").unwrap()` in `backend-rust/crates/core/src/lib.rs`: `mise run lint:rust` fails.
- In `backend-rust/crates/core/Cargo.toml`, put `[lints.clippy]` and `unwrap_used = "allow"` in place of the `[lints]` table: `mise run test:unit` fails.
- To verify on GitHub: the jobs `lint (rust)` and `test (rust)` run and pass; they have never run there.

## Verification
`mise run test:rust` (11 tests), `mise run lint:rust`, the 777 tests of `scripts/`, `mise run lint`, `mise run typecheck` and `mise run scan:dependencies` passed.
The fast check passed; only this section was edited after it. Its last line: "every job of the fast check passed; left to GitHub's CI: dependencies,services,compatibility,image,image-scan,e2e (the smoke test ran)". It does not run the Rust tasks, which were run by hand. It ran the conformance suite on the reference backend (210 tests), which is the check RUST-S0a asks for.
With the rules removed, 8 of the 11 Rust tests fail; the other 3 check that correct code is accepted. Eight settings changed one at a time each fail one Python test, and so does a crate with an empty lints table or its own. The assertions added after the review on `include-dev`, `all-features` and `wildcards` were not seen failing. The hooks were tried on a clone.
Red tests: the arbiter asked for five additions, then approved them.
Review: four reviews (correctness, design, risk, and a general one), then an arbiter. Two blocking findings: a crate could escape the lints with a table of its own (fixed, with a test), and CodeQL would run build scripts beside a write permission (Rust left out, RUST-Q14). The minor ones are fixed or listed under "Open points".
General review: done
Size: about 1,100 added lines before this report, without the lockfile. It is above 400 because about 750 are tests, most of them the deliberate faults, and the rest is configuration.
