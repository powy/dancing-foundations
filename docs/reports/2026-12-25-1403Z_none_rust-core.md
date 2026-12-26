# feat(backend-rust): read the settings, release flags, clock and identifiers

- **Task ID:** 2026-12-25-1403Z_none_rust-core
- **Spec / slice:** docs/specs/RUST-rust-backend.md, slice RUST-S0b (part: the core crate: settings, flags, clock and identifiers)
- **Ticket:** none
- **PR:** none yet · Stack: 3 of 86 on docs/rust-spec-documents, base build/rust-workspace
- **Feature flag:** none

## Context
The `core` crate of the Rust backend now reads its settings from the environment into typed values, and tests compare them with `contract/settings.md`: no variable unknown, none missing, same types and defaults (RUST-R5, settings part). It also holds the list of release flags, empty for now, and the only two places that may read the clock or create identifiers. The `FLAG-CLEANUP` check now covers Rust files (RUST-R26). No program runs yet, so nothing uses these settings.

What deserves the most attention: `settings/read.rs` against `contract/settings.md`, and the three choices below that depart from the spec's first plan (`config`, `chrono`, one flag list per backend).

## Decisions made during the work
- To confirm: the environment is read by about 230 lines of our own, not by the `config` crate (RUST-D53, which changes RUST-D18).
  `config` reads `APP_PORT=true` as port 1, accepts `yes` and `on`, and copies a refused value into its error, which the contract forbids. Alternative: keep it, with our own parser for every field.
- To confirm: no date library for now; `utc_now` returns the standard library's `SystemTime` (RUST-Q15).
  `chrono`, named by RUST-D34 and ADR-0172, was declared unmaintained on 2026-09-14 and both dependency scanners refuse it. Recommended: `time`, before the first row or response that holds an instant. Alternative: `chrono` with a dated exception, or `jiff`.
- To confirm: each backend has its own list of flags, compared with the comments of its own folder (RUST-D54).
  Alternative: one list for both, which would say a flag exists where nothing uses it.
- To confirm: the refusals that apply in production only, and the fixed keys of development and tests, are not built. `backend-rust/AGENTS.md` lists them.
  They must exist before a program starts in production. Alternative: add them here, in a change that is already large.
- To confirm: a value the contract does not describe is refused, not guessed: an empty text, a port above 65535, a number that is not finite.
  This includes an empty `APP_TRUSTED_PROXY_ADDRESSES`, which the Python backend reads as "trust no proxy". Recommended: state in the contract what empty means there, then align both.
- To confirm: `crates/core/clippy.toml` lifts the bans on the clock, the identifiers and the environment for this crate only, as ADR-0178 plans. Clippy reads one file, so the crate repeats the bans it keeps; a test compares the two files.

## Findings
- The `url` crate repairs what it reads: `https:///host` becomes `https://host`, and `/tenant/..` becomes no path. The settings check the text as well.

## Open points
- `APP_DATABASE_URL` and `APP_MIGRATION_DATABASE_URL` are not parsed: `not-a-url` is accepted until the change that opens the connection pool. The same holds for the trusted proxy addresses, until the server exists.
- The warning about a flag older than eight weeks comes from the `lint` job, which a change to Rust files alone does not start. The blocking part of the check does run there, in `unit`.
- The flag check always asks for the Python list, so a project that keeps only the Rust backend will have to change it.
- The `404` of a route whose flag is off comes with the first router, and the JSON logs of RUST-R5 with telemetry.

## How to check
- `mise run setup:rust`, then `mise run lint:rust` and `mise run test:rust` (they need `cc` and the network).
- Change a default in `backend-rust/crates/core/src/settings/read.rs`, for example `"8000"` to `"8001"`: `mise run test:rust` fails.
- Put `// FLAG-CLEANUP(ghost): remove` in `backend-rust/crates/core/src/lib.rs`: `mise run test:unit` fails, because no list declares `ghost`.
- To verify on GitHub: the jobs `lint (rust)` and `test (rust)` run and pass.

## Verification
The fast check passed; only this section was edited after it. Its last line: "ci-check: every job of the fast check passed; left to GitHub's CI: dependencies,services,compatibility,image,image-scan,e2e (the smoke test ran)". It does not run the Rust tasks: format, Clippy, the 40 Rust tests, cargo-deny and `mise run scan:dependencies` were run by hand on the final code and passed, on a machine where a wrapper around zig stood in for `cc`.
Red tests: 20 of 33 Rust tests and 11 Python tests failed before the code existed. The arbiter asked for six changes in two passes; they were made as written, which was its condition for approval. Five deliberate faults (swapped variables, a forgotten bound, a bound without its end, a value in a refusal, the environment ignored) each failed one test.
Review: four reviews (correctness, design, risk, and a general one), then an arbiter: nothing blocking. Of the minor findings, those worth fixing now were fixed, the tests first where behavior changed; the main ones left are under "Open points". There was no second review of the corrections.
General review: done, findings in .agent-review/round-1/general-review.md
Size: about 2,430 added lines without the lockfile and this report, far above 400; nearly half are tests. It could have been cut into three changes: settings, flags, and clock with identifiers.
