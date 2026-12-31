# backend-rust/AGENTS.md

Rules specific to the Rust backend, an alternative to `backend/` that respects the same contract (`docs/specs/RUST-rust-backend.md`, ADR-0123, ADR-0125). The root [AGENTS.md](../AGENTS.md) comes first: its rules and the documents it points to apply here too.

**What is built:** the workspace, its toolchain, its lints and its dependency rules, the `core` crate, and the program `app` with one command, `serve`, which answers `/healthz`, `/readyz` and a problem document for every other request that reaches the router. The HTTP library itself refuses what it cannot parse, with an empty `400`, `414` or `431` (RUST-D59). Each request that the router answers leaves a span, a measure of its duration and an access line (one whose caller leaves first has a span only); the logs are JSON lines on standard error; traces and metrics leave the process only when an `OTEL_EXPORTER_OTLP_*` endpoint is set.

**Not built, though the records ask for it:** one span per SQL statement and the span of a transaction (ADR-0050), with the first unit of work; the span of an outgoing call, with the first adapter; the check of the database at start; the answer to the stop signal (`ShutdownFlag` is read by `/readyz` and set by nothing, and `SIGTERM` ends the process at once, with the spans and measures not sent yet); the timeouts of a connection (`APP_KEEP_ALIVE_TIMEOUT_SECONDS`, the reading of the headers) and the statement timeouts of ADR-0172; closing the connections over `APP_DATABASE_POOL_SIZE` as soon as they are given back (they stay about ten idle minutes), with the first unit of work; the client's address behind a proxy; the constraints of a field (`validator`, ADR-0179) with the first route that has a body; the refusals that `contract/settings.md` keeps for production, and the fixed keys that development and tests use there; the `404` of a route whose flag is off, with the first flag; the date library (question RUST-Q15 of the spec: `utc_now` returns the standard library's instant until then); the rule that only adapter crates list `reqwest` (ADR-0178), with the first adapter; `missing_docs` on `auth` and `platform/*`, with the first of them; the ticket of a `TODO` in a `.rs` file, the cache of the CI jobs and Cargo's `min-publish-age` (ADR-0181); CodeQL on Rust (question RUST-Q14 of the spec).

## Commands

Run them from the repository root, through `mise`. They need a C toolchain on the machine (`cc`: the package `build-essential` on Debian and Ubuntu), because Rust uses the system's linker.

| Command | Does |
| --- | --- |
| `mise run setup:rust` | Install Rust, cargo-deny and cargo-nextest at their pinned versions, and download the crates; `mise run setup` does not |
| `mise run lint:rust` | Check the format, Clippy with every warning as an error, and cargo-deny (needs the network) |
| `mise run test:rust` | The tests, with cargo-nextest, after starting the test services (needs Docker) |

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

## The `core` crate

- `settings.rs`: `load_settings()` reads the environment once, at start, into the typed `Settings`; `settings_from(&variables)` does the same from a map, for a test. A setting is a field there, its reading in `settings/read.rs` (with its default, written as in `contract/settings.md`) and its row in that file; a test compares the names, the types and the defaults, and another gives each variable a value of its own. A refusal names the variable and the rule, never the value. A secret is a `SecretString`.
- `variables.rs`: how a variable of each type of the contract is read, by our own code and not the `config` crate (RUST-D53).
- `flags.rs`: `FLAGS`, the one list of release flags (ADR-0089), empty for now. Write each flag as a constant of this file, its name first and as a text, and list it in `FLAGS`: `repo_checks.flag_cleanup` reads the file without compiling it, and refuses a constant the list leaves out. This list is apart from the reference's, and answers for the `FLAG-CLEANUP` comments of `backend-rust/`. Read a flag with `settings.flags.is_enabled(&FLAG)`, at the edge only.
- `clock.rs` and `ids.rs`: `utc_now()`, `new_id()` (version 7) and `new_random_id()` (version 4). `crates/core/clippy.toml` replaces the workspace's file for this crate and lifts the bans on the clock, the identifiers and the environment; a ban added to the workspace's file is added there too, or `tests/lint_rules.rs` fails.
- `problems.rs`: `Problem::new(Code::NotFound)` is an error response. `build.rs` generates `Code` and `FieldCode` from `contract/problem-codes.json`, with the parameters of each code as fields: a new code is added to that file only. Its parameters are numbers; the build refuses another type (ADR-0083).
- `failure.rs`: `Failure`, the one `Err` of a function that serves a request and is no extractor (ADR-0179); reading the settings and creating the pool refuse with `InvalidVariable`. `?` turns any error into it, and a route that returns it answers `500` with no detail. The logs and the span get the type of the error and the place of the `?`, never its text (RUST-D63).
- `extract.rs`: `ApiJson`, `ApiQuery` and `ApiPath`, the only ways a route reads a request. Axum's own answer in plain text: its features `json`, `query` and `form` stay off in `Cargo.toml`, and Clippy bans its `Path`. Never read a body with `Bytes` or `String`. A route with no query parameter takes `ApiQuery<NoParameters>`, or it would ignore those it is sent. A body struct has `#[serde(deny_unknown_fields)]`.
- `routing.rs`: `get_only(handler)`, for a route that refuses `HEAD` as the contract does; a route table is a list of `Route`.
- `request_id.rs`: the middleware that gives each request its identifier, and `current_request_id()`.
- `logs.rs` and `redaction.rs`: the layer that writes each `tracing` event as one JSON line, with the keys of `contract/settings.md`. Write a log with the macros of `tracing` and fields (`tracing::info!(item_count, "created")`). A field or a text named as a secret is redacted; an error passed with `%error` is not, so never pass one: its text may quote a value. The texts of a library's event are never written (RUST-D66), and the HTTP libraries write their warnings only. The target of our own events starts with `app`: keep the default one, or start with it. `critical_line` is for what ends the process or a request, and needs no started log.
- `telemetry.rs`: `start_telemetry()`, called once by a command. A span is recorded only when it is opened with `target: SPAN_TARGET`, and its fields are exported as they are: never put a value a caller sent in one (RUST-D64).
- `request_trace.rs`: the middleware that records each request, with the route's template and never the address.
- `database.rs`: the connection pool, and the measure of its connections. An address with a parameter SQLx does not read is refused (RUST-D60).

## The `app` crate

- `commands.rs`: the command line. A command has a name (`app serve`) and the arguments of `contract/commands.md` (`-m app.serve`), which an image is started with.
- `assembly.rs`: `routes()`, the list of every route, and `assemble()`, which puts the layers and the fallbacks around it. The tests walk the list, so a new route is checked too: the methods it does not take, a parameter it does not know. Every route takes `GET` only for now; the first that takes another method extends that test.
- `health.rs` and `serve.rs`: the two health checks, and the process.
- `panics.rs`: the hook that records the place of a panic, in a line and on the open span, and never its message.

To run it: `cargo run -p app -- serve` in `backend-rust/`, with the development services started; mise gives it `APP_DATABASE_URL`.

## Rules

- **Rust's version** is in `rust-toolchain.toml`, repeated in `rust-version` of `Cargo.toml`; the versions of the Cargo tools are in `mise.toml` of this folder.
- **Banned calls** (environment, clock, identifiers, `thread::sleep`) are in `clippy.toml`; a rule added there or in `[workspace.lints]` comes with its deliberate fault in `tests/lint_rules.rs`.
- **Dependencies** follow `deny.toml`: its licenses are ADR-0094's list, crates come from crates.io only, TLS is rustls. It holds no exception; the first one brings the check of its date (ADR-0078).
- **A test that needs the program to answer** starts it with `start()` of `crates/app/tests/serve.rs`, which gives it a port no other test can be given. Never find a free port, release it, then use its number.
- **Test names:** a test of a requirement or of a `CASE-` identifier is in a module of that name, `rust_r28` for `RUST-R28` (ADR-0180).
