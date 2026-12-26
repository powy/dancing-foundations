# ADR-0180: Rust tests: cargo-nextest, one database per test cloned from a template by our own fixture

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Testing
- **Related:** spec decisions RUST-D26 and RUST-D27 (P2; given a record for room). The Rust counterpart of ADR-0030 (pytest), ADR-0031 (one database per test) and ADR-0032 (the test PostgreSQL)

**What is decided.** Which runner runs the Rust tests, how each test gets its database, how HTTP tests call the application, and how a test carries a requirement or case identifier.

## Runner

| Option | Pros | Cons |
| --- | --- | --- |
| **cargo-nextest (0.9.152) (chosen)** | Each test runs in its own process, so a leaked connection or a panic cannot disturb another test; runs tests of the whole workspace in parallel; per-test timeouts; JUnit report, which the case-coverage check of ADR-0124 reads; clear output of the failing test only | A tool to install (pinned by mise); documentation tests are not run by it, so `cargo test --doc` stays as a second, short command; one process per test makes "once per session" set-up something to design (below) |
| The built-in `cargo test` | Nothing to install | Tests of one binary share a process; no JUnit report or timeouts without extra tools; binaries run one after the other |

The language's built-in `#[test]` and `#[tokio::test]` attributes are the framework; there is no pytest-like choice to make. Fixtures are plain functions that return a guard value which cleans up when dropped.

## One database per test (ADR-0031)

| Option | Pros | Cons |
| --- | --- | --- |
| **Our own fixture: a template migrated once, one clone per test with `CREATE DATABASE … TEMPLATE`, real roles (chosen)** | The same mechanism, cost and guarantees as the reference (41 ms per clone measured there); real commits everywhere; migrations run by the owner role, test code connected as the application role, databases created by the test-only administrator role (ADR-0081) | About two hundred lines of test support to write and harden, as the reference did |
| SQLx's `#[sqlx::test]` | Built in: a fresh database per test, migrations applied, cleaned up | It applies the migrations to every new database instead of cloning a template, so the cost grows with the number of migrations; it connects with one role for everything, so the two-role model of ADR-0081 is not exercised and a missing grant would not fail a test |
| One transaction per test, rolled back | Fastest | No real commit: the outbox, the queue, the rate limiter and the unit-of-work helper all depend on commits (ADR-0031's own reason) |

**Mechanics, following ADR-0031 point by point.**

1. **The template is built before the tests start,** by the `test` task: `app migrate` runs both migration series against a template database, as the owner role. Its name contains a hash of the migration files, so a local run reuses it and CI always builds it (the cache of ADR-0031).
2. **One template per parallel slot.** PostgreSQL refuses a clone while a session is connected to the source, and ADR-0031 chains templates for that reason. nextest gives each running test a slot number in an environment variable; the first test of a slot clones the migrated template into that slot's own template, under an advisory lock, and later tests of the slot clone from it. The exact variable and its guarantee are confirmed against the pinned nextest when the fixture is written.
3. **The hardened helper** is the one of ADR-0031: other sessions evicted from the template before a clone, `DROP DATABASE … WITH (FORCE)` after the test through the same helper, no retry loop, and the regression test that holds a session open on a template.
4. **One fixture,** `test_db()`, which returns the pool of the application role on the fresh database. Tests never ask for "a new database" by another way, so the hybrid of ADR-0031 stays possible by changing this one function. Its thresholds (40 % of suite time, 10 seconds for one file) apply to the Rust suite too, measured the same way.
5. **Tests that need real commits** are named so (`real_commit` in the module path), although every test has them, as the reference marks them.
6. **The test server** is the `postgres-test` service of the base (ADR-0032), unchanged.

## HTTP tests

In process, with no socket: the test builds the same `Router` as the binary and calls it through Tower (`oneshot`), the counterpart of httpx's `ASGITransport`. A small client of our own (about fifty lines) keeps cookies, adds the CSRF header and decodes problem documents. `axum-test` (21.1.0) offers the same and is the alternative; it is one more crate whose major versions must follow Axum's.

Every test response passes through one assertion that it is valid for the OpenAPI document, the same rule as the conformance suite (ADR-0124).

## Identifiers in tests

The project kit puts requirement identifiers in tests (`@pytest.mark.req("RFD-R1")` in pytest). Rust test names cannot hold `-` or `:`, and a custom attribute would need a procedural macro crate. The convention is a module named after the identifier, lower-cased with underscores:

```rust
mod case_auth_012 {
    #[tokio::test]
    async fn idle_expiry_ends_the_session() { /* … */ }
}
```

The JUnit report then shows `case_auth_012::idle_expiry_ends_the_session`, and the check of ADR-0124 maps it back to `CASE-AUTH-012`. Requirement identifiers of a spec (`RUST-R7`, `rust_r7`) use the same form.

There are two families of case identifiers, never renumbered (ADR-0124). `CASE-<AREA>-NNN` is a case of `contract/behavior-cases.md` that HTTP cannot see: each backend has its own test carrying it, and in Rust that is the module name above. `CONF-<AREA>-NNN` is a case of the shared conformance suite in `conformance/` (TypeScript, Vitest), run once against every backend: it never appears in a Rust test.

## Which tests run when

The Rust tests of this record run on every pull request that touches the Rust backend, with the document and client comparison, the schema comparison and the conformance suite against the Rust image; a change in `contract/` or `conformance/` counts as touching every backend. In the merge queue the Rust image gets one smoke journey (sign up, sign in, one item; one operator sign-in); the full Playwright suite runs on the reference there. Nightly, the full Playwright suite runs on the Rust image, non-blocking and reported.

## The rest

- **Tasks in tests** run in process and at once through the task interface's test mode; the atomic enqueue and a killed worker are proven against the real engine (ADR-0177).
- **Time** is an argument (ADR-0178), so a test passes the instant it wants; nothing sleeps.
- **External services:** the fake adapter for business code; the adapter itself against a local mock server (`wiremock` 0.6.5, or a few Axum routes on a random port).
- **Queries checked against the schema.** `cargo sqlx prepare --check` fails CI when a query no longer matches the migrated schema or the committed metadata is stale (ADR-0172); it plays the part of `alembic check`.
- **Trace-based tests** (at most N queries for an endpoint, no transaction span open during an external call) use the in-memory span exporter, as ADR-0050.
- **Coverage,** when a project reports it: cargo-llvm-cov (0.9.4).
- **mise tasks:** `test:rust`, `test:unit:rust` (no database), `lint:rust`, joined to `test` and `lint` when `BACKEND=rust` (ADR-0123).

**Depends on:** ADR-0030, ADR-0031, ADR-0032, ADR-0050, ADR-0081, ADR-0123, ADR-0124, ADR-0172, ADR-0173, ADR-0177, ADR-0178.

## Sources

- [cargo-nextest](https://nexte.st/) (0.9.152), [its execution model](https://nexte.st/docs/design/why-process-per-test/), [JUnit output](https://nexte.st/docs/machine-readable/junit/), [environment variables](https://nexte.st/docs/configuration/env-vars/)
- [SQLx, `#[sqlx::test]`](https://docs.rs/sqlx/latest/sqlx/attr.test.html)
- [PostgreSQL, template databases](https://www.postgresql.org/docs/current/manage-ag-templatedbs.html)
- [axum, testing example with `oneshot`](https://github.com/tokio-rs/axum/tree/main/examples/testing)
- [axum-test](https://crates.io/crates/axum-test), [wiremock](https://crates.io/crates/wiremock), [cargo-llvm-cov](https://github.com/taiki-e/cargo-llvm-cov)

## Consolidation notes

Changed on 2026-12-14 to follow the rulings of `RECONCILIATION.md`, a file that is not in the repository.

- **R20:** ADR-0175 became ADR-0124; ADR-0170 became ADR-0123 for the `BACKEND` setting.
- **R3, R4:** the two identifier families `CONF-<AREA>-NNN` and `CASE-<AREA>-NNN`; only `CASE-` appears in Rust tests. The module convention is unchanged; R4 calls it a "test name prefix", which the module path is.
- **R12:** new section "Which tests run when" (conformance on every pull request, one smoke journey in the merge queue, full Playwright nightly).
- final check: task `test:rust:unit` renamed `test:unit:rust` (per-backend suffix, as `test:unit:nest`), R10.
