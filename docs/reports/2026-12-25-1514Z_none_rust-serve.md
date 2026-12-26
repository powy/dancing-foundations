# feat(backend-rust): serve the health checks

- **Task ID:** 2026-12-25-1514Z_none_rust-serve
- **Spec / slice:** docs/specs/RUST-rust-backend.md, slice RUST-S0b (part: the serve command, its health routes and a problem document for every framework error)
- **Ticket:** none
- **PR:** none yet · Stack: 4 of 86 on docs/rust-spec-documents, base feat/rust-core
- **Feature flag:** none

## Context
The Rust backend now runs: `app serve` answers `/healthz` and `/readyz` (RUST-R10). Every other request that reaches the router gets a problem document whose code comes from `contract/problem-codes.json`, and no answer repeats what was sent or what an error says (RUST-R15). The change also holds the extractors that later routes will read a body, a query or an address with, in place of Axum's, whose refusals quote the value.

What deserves the most attention: `crates/core/src/extract.rs` and its folder, which decide what a caller is told; `crates/core/src/database.rs`, for what it refuses in an address and when it verifies the server; and the Zlib license added to ADR-0094.

## Decisions made during the work
- To confirm: the kind of a fault of shape is read from the start of serde's message (RUST-D55).
  serde gives it nowhere else. A test shows each entry of the table. Alternative: an error type of our own for every deserializer.
- To confirm: Axum is built without its features `json`, `query` and `form`, and Clippy bans its `Path` (RUST-D56).
  Alternative: a layer that rewrites every error response.
- To confirm: TLS to the database is rustls with `ring` and the certificates of the machine (RUST-D57).
  The list of certificates that crates embed has a license ADR-0094 does not accept. An empty image will need a certificate file. Alternative: accept that license.
- To confirm: the license Zlib is accepted, in ADR-0094 and the lists that repeat it.
  It is permissive, and a dependency of SQLx has no other. Alternative: a dated exception for that crate.
- To confirm: the program takes both `app serve` and `-m app.serve`, the arguments of the contract (RUST-D58).
- To confirm: what hyper cannot parse as HTTP keeps hyper's answer, a `400`, `414` or `431` with no body (RUST-D59).
  Nothing sent is in it, and hyper has no hook. Alternative: leave it to the proxy.
- To confirm: a database address with a parameter SQLx does not read is refused (RUST-D60).
  SQLx goes on without it and logs its value. This also refuses harmless ones such as `connect_timeout`, which the Python backend accepts. Alternative: drop a list of harmless ones.
- To confirm: a repeated query parameter is refused, while the Python backend reads the last one. The contract says nothing.
  Recommended: state it in the contract, then align both. In a body, the last of a repeated field is read, as in Python.
- To confirm: a body is limited to 2 MB, Axum's default, until a route needs another limit.
- To confirm: `HEAD` on a `GET` route is a `405`, as in the Python backend; Axum would answer it.
- To confirm: nothing sets the shutdown flag that `/readyz` reads. The ordered shutdown is another part of the slice.
- To confirm: `mise run test:rust` now starts the test services, so it needs Docker.

## Findings
- `serde_json` fills a struct from an array, in the order of its fields, even with `deny_unknown_fields`. `extract/strict_json.rs` refuses it, except in a variant with fields of an enum.
- SQLx verifies no certificate with `sslmode=require`, even when the address names one. libpq does, and so does this backend now.
- Rust prints the message of a panic before any layer can catch it. The process now prints the place and the backtrace only.

## Open points
- The connections over `APP_DATABASE_POOL_SIZE` stay open about ten idle minutes; the contract asks to close them when they are given back. With the first unit of work.
- A value in an address refused by an enum or by a type with a rule of its own is reported at `["path"]`: Axum does not say which parameter.
- Nothing forbids `Bytes` or `String` as the extractor of a body, except the rule in `backend-rust/AGENTS.md`.
- `build.rs` writes the generated enum in one long function, to split when the registry's format changes.
- `backend-rust/AGENTS.md` lists the rest: logs, the check of the database at start, the timeouts of a connection and of a statement.

## How to check
- `mise run setup:rust`, then `mise run lint:rust` and `mise run test:rust` (they need `cc`, Docker and the network).
- `mise run services:dev`, then `mise exec -- cargo run -p app -- serve` in `backend-rust/`, and with `curl -i` on port 8000: `/readyz` is `200`; `/nowhere` is a `404`, `/healthz?x=1` a `422` and `-X POST /healthz` a `405`, all problem documents.
- Remove `.method_not_allowed_fallback(…)` from `crates/app/src/assembly.rs`: `mise run test:rust` fails.
- To verify on GitHub: the jobs `lint (rust)` and `test (rust)` run and pass, the second with its database.

## Verification
The fast check passed; only this section was edited after it. Its last line: "ci-check: every job of the fast check passed; left to GitHub's CI: dependencies,services,compatibility,image,image-scan,e2e (the smoke test ran)". It does not run the Rust tasks: `mise run lint:rust`, `mise run test:rust` (79 tests) and `mise run scan:dependencies` were run by hand on the final code and passed, on a machine where a wrapper around zig stood in for `cc`.
Red tests: 32 of 71 Rust tests failed before the code existed (31 on the missing code, one on a wrong fault of the lint test, then corrected). The arbiter asked for three changes to the tests; they were made as written, which was its condition for approval.
Deliberate faults, each in a copy: eight before the review, of which one, the removal of the router's `405` fallback, failed no test; a test was added. Six after the corrections, that one included: each failed a test.
Review: four reviews (correctness, design, risk, and a general one), then an arbiter: 18 findings, one blocking, the message of a panic on standard error. It is fixed, with 12 minor ones and half of another (repeated names, for a body only), the tests first where behavior changed. One minor finding was rejected (three similar character checks follow three separate rules), one asked for no change, and those left are under "Open points" or to confirm. There was no second review of the corrections.
General review: done, findings in .agent-review/round-1/general-review.md
Size: about 2,500 added lines without the lockfile and this report, far above 400; about 1,030 are tests. It could have been cut into three changes: the problem documents, the extractors, and the program.
