# RUST: Rust backend

Scope: backend-rust
Status: draft

**How to read this draft.** Nothing here is approved. The decisions that are hard to change (P1) each have a record, status *Proposed*, with alternatives and sources. What every backend shares is in the shared records ADR-0120 to ADR-0125 (contract, schema, authentication, layout and CI, conformance suite, what "compatible" means); what is specific to Rust is in ADR-0171 to ADR-0174 and ADR-0176 to ADR-0178. Three groups of smaller decisions have a record for room (ADR-0179 to ADR-0181). The others are one line each in *Decisions*. Versions were read online on 2026-12-14: Rust 1.100.1, edition 2024. The owner's answers go in *Open questions*; the default applies where a line is left empty.

**Consolidated on 2026-12-14.** This spec was aligned with the coordinator's rulings (`RECONCILIATION.md`, R1 to R51, a file that is not in the repository) and with the other specs. Numbers ADR-0170 and ADR-0175 are not used: their content is in ADR-0125 and ADR-0124. What changed is listed in *Decisions*, under "From consolidation". The contract files themselves are the work of the spec CTR (`CTR-backend-neutral-contract.md`).

## Goal

A project started from the foundation can choose a backend written in Rust in place of the FastAPI one. The web application, the mobile application and the backoffice work with it unchanged, the database has the same tables and rights, and every guarantee the decision records promise holds. The choice is made once, at the start of a project; the foundation proves in CI that the two backends are interchangeable.

## Non-goals

- Running two backends in one project, or a Rust service beside FastAPI.
- Changing the API contract, the schema or any accepted decision of the base to suit Rust. Where the reference must be restated so a second language can follow it, that work belongs to the spec CTR and ADR-0120 to ADR-0125; it changes no decision.
- A Rust version of the reference's internals: the queue's tables, the migration history and the module layout are Rust's own (ADR-0125).
- Changing backend on a database that already holds data, as a supported feature. Stored formats are shared and tested, so it is possible for the contract schema; it is not tested as a journey, and the job engine's tables are never portable (ADR-0121).
- Performance targets. The Rust backend is expected to use less memory and CPU; nothing here depends on it and nothing is measured.
- A desktop application. Tauri is noted in ADR-0171 as a later possibility only.
- An administration framework, an ORM, server-rendered pages.
- Bearer sessions, the operator sign-in and the operator API before the reference has them: they follow the proposed ADR-0107, ADR-0111, ADR-0113 to ADR-0119, ADR-0190 and ADR-0191 once accepted and built on FastAPI.
- A second factor or an operator grant on accounts. Operators are a separate identity with their own tables (ADR-0116); account sessions have no "audience".

## Requirements

Compatibility

- RUST-R1: Every operation of the reference OpenAPI document exists in the Rust backend with the same path, method, parameters, request and response schemas, status codes, headers, operation identifier and schema names, and no other operation exists; operations declared in `backend-rust/conformance-gaps.toml` are absent until built. After normalization, the TypeScript client generated from the Rust document is identical to the one generated from the committed file, and oasdiff reports no difference.
- RUST-R2: A database migrated by the Rust backend equals the contract schema `contract/schema.sql`: the same tables, columns, types, defaults, constraints, indexes (names included), functions and role rights, except the objects listed in `contract/schema-exclusions/rust.txt` (migration bookkeeping, the job engine's objects, nothing else).
- RUST-R3: The shared conformance suite (`conformance/`, cases named `CONF-<AREA>-NNN`) passes against the Rust backend's production image, and every case of `contract/behavior-cases.md` that HTTP cannot see (`CASE-<AREA>-NNN`) has a passing Rust test, except what a dated entry of `backend-rust/conformance-gaps.toml` declares.
- RUST-R4: Durable values stored in the contract schema use the formats of `contract/stored-formats.md` and pass the vectors of `contract/auth-vectors.json`: an account created by the reference's seed signs in through the Rust backend with its password, and its sessions' and tokens' hashes use the same algorithm and encoding.
- RUST-R5: The Rust backend reads the environment variable names of `contract/settings.md`, offers the required command set of `contract/commands.md` with the same names, arguments, exit codes and `--json` output, and writes logs with the same keys (`request_id`, `trace_id`, `span_id`, level, message, timestamp).
- RUST-R6: A difference between the backends that is neither a dated gap nor in the short list of things private to a backend (schema exclusions, free text of the documents, opaque values such as cursor content, `ETag`, idempotency fingerprint and rate-limit key) fails a check.

Process

- RUST-R7: One binary provides `serve`, `worker`, `backoffice` (when ADR-0114 is accepted), `migrate`, `openapi` and the required commands of `contract/commands.md`, from one image.
- RUST-R8: `serve` and `worker` refuse to start on another project's database, on a database with no identity, and on one that lacks a migration the binary knows, for either migration series; they start with a warning on a database that has a migration the binary does not know. In production they refuse unsafe configuration as the reference does.
- RUST-R9: On `SIGTERM`, `/readyz` fails first, open streams are told to close, the draining delay passes, requests in progress finish within the timeout, then clients and the pool close. The worker stops fetching and lets running jobs finish. Proven on a real process.
- RUST-R10: `/healthz` checks nothing external; `/readyz` checks the database within a short timeout and the shutdown flag.

Data and transactions

- RUST-R11: No database connection is reachable outside a unit-of-work block; the block commits before the response is built; a failing commit gives the client an error; no block is open during an external call.
- RUST-R12: A job can be enqueued only on the connection of a unit-of-work block. A rolled-back block leaves no job, a committed one exactly one, and nothing is visible to another connection before the commit.
- RUST-R13: Every static SQL statement is checked against the migrated schema at build time, and CI fails when the committed query metadata is stale.
- RUST-R14: The application connects as the limited role; migrations run as the owner role through `migrate` only; each migration grants its objects' rights to the role named in configuration.

API behavior

- RUST-R15: Every response under `/api` that reports an error is a problem document of ADR-0083 whose code and parameters come from the shared registry; no default answer of the framework reaches a client, and no submitted value, exception text or SQL appears in a response.
- RUST-R16: Cursor pagination, allow-listed sorting and filtering, merge-patch updates (absent, `null`, value), `ETag` and `If-Match` with `412` and `428`, idempotency keys, instants in UTC with six digits, decimals and large integers as strings behave as ADR-0060 to ADR-0063, ADR-0067 and ADR-0068 state.
- RUST-R17: A well-formed request body with constraint errors receives every one of them; a body with a shape error receives at least one error with its location. This is what the contract states (`contract/behavior-cases.md`, RUST-D12), not a difference.

Authentication and organizations

- RUST-R18: The authentication crate serves the routes of the reference's package with the same contract: sessions, cookie, CSRF, sign-up, verification, sign-in, sign-out, reset, email change, re-authentication, linking, OIDC, rate limits (ADR-0017 to ADR-0019, ADR-0070 to ADR-0072, ADR-0085).
- RUST-R19: The authentication crate depends on no other crate of the workspace, never commits the caller's transaction, sends email only through the email port, and is proven installable by a consumer project built from the packaged crate, with an upgrade test from its previous release.
- RUST-R20: Password hashing uses Argon2id with the parameters of the shared configuration, off the async runtime, under a semaphore sized from the memory budget, after the rate limiter; an unknown account costs comparable work.
- RUST-R21: Every organization route answers `404` to a non-member through one extractor returning the organization context; permissions go through one `can()` function; membership is re-checked inside the unit-of-work block.

Mechanisms

- RUST-R22: Email goes through the outbox and a task; SMTP to Mailpit in development and CI, the provider's HTTP API in production; the texts come from the shared `.po` catalogs of `contract/emails/`; the layout templates are the Rust backend's own files. Each email has the recipient, language, subject and exact link form the contract states.
- RUST-R23: Files go through a `FileStorage` trait with local and S3-protocol implementations passing the same contract tests, and the states and cleanup tasks of ADR-0059.
- RUST-R24: Each external service has one adapter with a shared client, connect and read timeouts, a total deadline, bounded retries on transient errors only and a concurrency limit; webhooks are verified on the raw body, stored, deduplicated and processed by a task.
- RUST-R25: Traces, metrics and JSON logs with `request_id`, `trace_id` and `span_id` are produced as ADR-0050 states, export off without an endpoint; a marker sent through a reset, an invitation, an upload and a failing validation appears in no log and no span.
- RUST-R26: Release flags are declared in one typed list, off by default, overridable by `FLAG_<NAME>`, checked at the edge with `404`, all on in tests, and covered by the `FLAG-CLEANUP` check.
- RUST-R27: The binary serves the built frontend with the caching and routing rules of ADR-0082 and the security headers of C10.

Structure and tooling

- RUST-R28: A feature crate cannot depend on another feature crate, `core` on no workspace crate, a platform crate on no feature; a test fails on a manifest that breaks this.
- RUST-R29: The workspace contains no `unsafe` code; `unwrap`, `expect`, `panic!`, printing macros, direct clock, environment and identifier calls outside `core`, and wildcard arms on outcome enums fail the lint.
- RUST-R30: Dependencies with a known vulnerability, a license outside ADR-0094's list, a source other than crates.io, or a banned crate fail CI; the image is scanned with its embedded dependency list.
- RUST-R31: `mise run setup`, `dev`, `test`, `lint`, `e2e` work with `BACKEND=rust` on a clean machine with no tool installed by hand, except a C toolchain (RUST-D51).

## Constraints

- The shared working assumptions: backends are interchangeable; the API contract is the meeting point; one PostgreSQL schema. The Rust backend mirrors each accepted record of the table "Each backend decision of the base and its Rust counterpart"; where a record names a Python tool, the mapping is in *Decisions*.
- PostgreSQL only, version 18 at least (ADR-0007, ADR-0075); no other service to develop and test.
- Only permissive and MPL-2.0 dependencies (ADR-0094), with the additions ADR-0181 names, made as dated amendments with the first `Cargo.lock`.
- Linux and WSL 2; macOS expected to work (ADR-0088).
- Vocabulary of ADR-0090: *account*, never *user*; US English.
- The reference never waits for the Rust backend (ADR-0125).
- The contract is the set of files in `contract/` (spec CTR). This spec adds none and changes none; what the Rust backend needs from them is listed in *Contracts*.
- The Rust backend starts after the Nest.js backend.

## Open questions

| ID | Question | Default assumption | If wrong | Answer | Why |
|---|---|---|---|---|---|
| RUST-Q1 | Is the Rust backend kept in the same repository as the reference, with CI proving parity? | Yes, `backend-rust/` | A separate repository imports the contract as a versioned dependency; ADR-0123 and ADR-0125 change | | |
| RUST-Q2 | When the reference changes the contract, must the Rust backend follow in the same pull request? | No: dated gaps, the reference never waits (R5, ADR-0125; the same rule for Nest.js) | Every contract change costs each backend before merging | | |
| RUST-Q3 | Should stored data be portable between backends (a project can change backend with a maintenance window)? | Stored formats are shared and proven by vectors; changing backend on live data is possible for the contract schema but not a supported or tested feature (R7) | RUST-R4 and its test are dropped; `contract/stored-formats.md` is no longer needed by this backend | | |
| RUST-Q4 | Schema ownership: per-backend migrations compared in CI, or one shared set of SQL migrations for all backends (which replaces Alembic in the base)? | Per-backend, compared with `contract/schema.sql` (R6, ADR-0121) | The base moves to plain SQL migrations run by dbmate; ADR-0011 is superseded; ADR-0121 takes its other option; ADR-0173 keeps its rules but SQLx's runner is replaced, or reads the shared files | | |
| RUST-Q5 | Authentication is written once per backend. Keep in-house authentication in each, or move every backend to a shared identity server (reopens ADR-0017)? | In-house in each, proven by one shared suite | A different foundation: the auth routes, tables and sessions change for all backends and frontends | | |
| RUST-Q6 | A body with a shape error: is "at least one error" enough, or must every error be listed as Pydantic does? | Settled by the contract (R8): at least one entry for a shape error, all violated constraints for a well-shaped body. The Rust backend conforms; nothing is a difference any more | If the owner wants the contract to promise the full list: bodies are validated against the document's schema at run time (ADR-0179, third option), in Rust and in Nest.js | | |
| RUST-Q7 | Job engine: apalis if it passes the proof, else our own queue. Or our own queue at once, to avoid depending on a young library? | apalis after the proof | S2 builds the queue directly; ADR-0177's order is reversed | | |
| RUST-Q8 | Conformance suite in TypeScript on the end-to-end stack? | Yes, with Vitest, in `conformance/` (R3, ADR-0124). This spec first proposed Playwright's runner | In Python (pytest and httpx): the stack helpers are written a second time | | |
| RUST-Q9 | Email texts shared between backends? | The texts, yes: gettext `.po` catalogs in `contract/emails/`. The layout templates, no: each backend has its own (MiniJinja here) (R9). This spec first proposed shared Jinja files | Shared template files in the subset both engines accept: one more thing to keep equal, and Nest.js cannot read them | | |
| RUST-Q10 | The image: a static binary on an empty final stage? | Yes | The Alpine base of the reference, with a musl binary | | |
| RUST-Q11 | When is the Rust backend built? | After the Nest.js backend, which itself starts once the example feature (`items`) and the mobile session routes (ADR-0107) exist on FastAPI (R13). The contract files and the first conformance cases are made during the base's first steps (spec CTR), not by this spec | Built in parallel, it chases a moving contract and the gaps file grows | | |
| RUST-Q12 | Does the Rust backend implement the backoffice and mobile session routes? | Yes, as its last slices (S8, S9), as declared gaps until then. For the backoffice the minimum is sign-in, operators, accounts and health; other modules may stay declared gaps, left out of the manifest (R5, ADR-0191) | A project choosing Rust has no backoffice or mobile application | | |
| RUST-Q13 | Environment variable names: equal across backends? | Yes, the names of `contract/settings.md`: a shared setting never carries a framework word; a setting only one backend reads carries that backend's prefix (R10) | Two `.env.example` files and two deployment guides | | |
| RUST-Q14 | (from S0b) CodeQL analyzes Rust by compiling and running the `build.rs` scripts of the code and of its dependencies. ADR-0095 (accepted) lets no code of the repository run in the CodeQL job, the one with a write permission. How is Rust analyzed? | Not analyzed until answered. Recommended: a job with a read-only token analyzes Rust and uploads nothing; a second one, which runs no code, sends its results; ADR-0095 is amended | `rust` joins the matrix as it is, and ADR-0095 accepts that build scripts run beside the write permission | | |
| RUST-Q15 | (from S0b) Which library holds dates and instants? RUST-D34 and ADR-0172 name `chrono`, declared unmaintained on 2026-09-14 with no fixed version (RUSTSEC-2026-0543): cargo-deny and OSV-Scanner refuse it | None yet: `utc_now` returns the standard library's `SystemTime`. Recommended: `time`, which ADR-0172 weighed and which SQLx supports, before the first row or response that holds an instant; ADR-0172 is corrected with it | `chrono` stays, with a dated exception in `deny.toml` and `osv-scanner.toml`; or `jiff`, for which ADR-0172 found no native SQLx support | | |

## Decisions

<!-- By: agent, all proposed. P1 = hard to change; P2 = clear recommendation; P3 = for confirmation. -->

P1, each with its record

- RUST-D1 (by: agent, P1): An interchangeable alternative in `backend-rust/`, equal on wire contract, logical schema and named behavior; stored formats shared and proven by vectors (changing backend on live data is not a supported feature); dated gaps. Why: only what is observable must be equal, and each equality has a proof. The definition of "compatible" and the gap policy are shared by every backend. ADR: ADR-0125 (shared; replaces the unused ADR-0170)
- RUST-D2 (by: agent, P1): Axum 0.8 on Tokio and Tower; one binary with subcommands. `app` is the working name of the executable in this text; the final name is the one `contract/commands.md` gives (fixed by CTR-S3 from the FastAPI image), shared by every image. Why: the most used, maintained by the runtime's team, imposes nothing. ADR: ADR-0171
- RUST-D3 (by: agent, P1): SQLx 0.9 with compile-time checked queries and offline metadata; explicit unit-of-work block. Why: the schema is given; every statement is checked against it. ADR: ADR-0172
- RUST-D4 (by: agent, P1): Each backend owns its migrations; CI compares the migrated schema with `contract/schema.sql`; in Rust, SQLx migrations, two series, `app migrate`. Why: a derived project needs one tool; the base does not change. ADR: ADR-0121 (shared: who owns the schema, the comparison), ADR-0173 (Rust migrations)
- RUST-D5 (by: agent, P1): The OpenAPI documents (public and operator) are generated from Rust with utoipa 6 and compared with the committed `contract/openapi.json` and `contract/openapi-operator.json`; the generated client must be identical and oasdiff must report no difference. Why: a Rust project must still generate its contract from code. ADR: ADR-0120 (shared: the reference and the comparison), ADR-0174 (generation in Rust)
- RUST-D6 (by: agent, P1): Behavior proven by the shared black-box suite in TypeScript with Vitest on the end-to-end stack (`CONF-` cases), a list of named cases each backend tests itself (`CASE-`), and fuzzing with Schemathesis as a non-blocking job. Why: reuses the stack; counts what cannot be seen from outside. ADR: ADR-0124 (shared; replaces the unused ADR-0175)
- RUST-D7 (by: agent, P1): Authentication of accounts is the workspace crate `auth`, versioned, with ports as traits, proven by the shared suite and a consumer project. Why: no Rust library provides the contract. ADR: ADR-0122 (shared: one specification, stored formats, vectors), ADR-0176 (the crate)
- RUST-D8 (by: agent, P1): A Cargo workspace with one crate per module of the three levels, checked by Cargo and a metadata test. Why: the compiler enforces boundaries. ADR: ADR-0178
- RUST-D10 (by: agent, P1): apalis-postgres behind the task interface after a nine-point proof; our own queue as the fallback. Why: young ecosystem; trust the proof. ADR: ADR-0177

P2

- RUST-D9 (by: agent, P2): `Result<Outcome, Failure>`: `Err` is always a failure, business outcomes are enum variants in `Ok`, no wildcard arm; `anyhow` for the failure type, `thiserror` for adapter categories. Why: `?` then carries failures only. ADR: ADR-0179
- RUST-D11 (by: agent, P2): Validation with serde and `validator` 0.21, mapped explicitly to public codes; `garde` is the alternative. Why: its errors are a code and parameters, the shape ADR-0083 needs. ADR: ADR-0179
- RUST-D12 (by: agent, P2; changed by consolidation, R8): A body with a shape error (wrong JSON type, missing required field, unknown field, malformed JSON) lists at least one error; a well-shaped body lists all its violated constraints. This is now what the contract says (`contract/behavior-cases.md`), so it is conformance, not a documented difference. Why: serde stops at the first shape error; listing all of them means validating every body against the document. ADR: ADR-0179
- RUST-D13 (by: agent, P2): Email transport: `lettre` 0.11 over SMTP with rustls for Mailpit; in production our own adapter on the provider's HTTP API through the shared `reqwest` client, with an idempotency key. The `resend-rs` SDK (0.42) is the alternative. Why: ADR-0065 wants the timeouts, retries and client of every adapter set in one place, which an SDK hides. ADR: none
- RUST-D14 (by: agent, P2; narrowed by consolidation, R9): Email texts come from the shared gettext `.po` catalogs of `contract/emails/`, read at build time and compiled into the binary (`polib` 0.3 to read them), plural rules from ICU data. The layout templates are the Rust backend's own MiniJinja 3.1 files, in `backend-rust/`, embedded in the binary; they hold layout and named values only, the texts come through a `gettext` function. Alternatives: Askama (templates checked at compile time), possible now that the template files are no longer shared; Fluent for the texts, which shares nothing. Why: the emails are the same product text in every backend, so the texts exist once; a layout is cheap to write per backend and Nest.js uses React Email, which cannot read Jinja. The only maintained pure-Rust reader of compiled catalogs is from 2019, hence compiling at build time. ADR: none
- RUST-D15 (by: agent, P2): Files: our own `FileStorage` trait over the `object_store` crate 0.14 (S3 protocol, Google, Azure, local disk, memory; signed URLs). `aws-sdk-s3` is the fallback. Why: it is the library under the reference's obstore (per obstore's repository; not confirmed on its documentation pages), so both backends meet providers with the same behavior. ADR: none
- RUST-D16 (by: agent, P2): External calls: one `reqwest` 0.13 client per service (rustls by default), created at start and closed at shutdown; retries with `backon` 1.7 on transient errors only; a total deadline with Tokio's timeout; a semaphore per service. Alternatives: `reqwest-middleware` with `reqwest-retry`, Tower's retry layer. Why: `backon` is the counterpart of stamina: bounded, with jitter, little to configure. ADR: none
- RUST-D17 (by: agent, P2; standard output replaced by RUST-D61): Instrumentation: `tracing` for spans and logs, JSON lines on standard output with the trace identifiers injected, bridged to OpenTelemetry (crates 0.33 with `tracing-opentelemetry` 0.34), OTLP export only when an endpoint is set, pinned and updated as one set. Secrets are typed (`secrecy`), so they cannot be printed; a key-name redaction layer remains for the rest. Why: `tracing` is the ecosystem's standard. Stated limit: OpenTelemetry for Rust is still 0.x, with traces declared beta, metrics and logs stable; a breaking release every few months is expected. ADR: none
- RUST-D18 (by: agent, P2; the `config` crate replaced by RUST-D53): Configuration: one typed settings struct read once at start from environment variables with the `config` crate 0.15, validated, refused in production when unsafe; no `.env` reader in the binary (mise loads it in development). Alternatives: figment (no release since 2024), confique, envy (unmaintained). ADR: none
- RUST-D19 (by: agent, P2): Serving the frontend: `tower-http`'s file service for the files, with our own fallback and cache-header layer implementing ADR-0082's table, tested as in the reference. Why: the fallback rules are not what any file service does by default. ADR: none
- RUST-D21 (by: agent, P2): Clippy default groups, `pedantic` with a written allow-list, chosen restriction lints, warnings as errors. ADR: ADR-0181
- RUST-D22 (by: agent, P2): OSV-Scanner on `Cargo.lock` for vulnerabilities; cargo-deny for licenses, bans, sources and unmaintained crates; `cargo auditable` for the image scan. ADR: ADR-0181
- RUST-D24 (by: agent, P2): A static musl binary with mimalloc on an empty final image; Alpine as the fallback. ADR: ADR-0181
- RUST-D26 (by: agent, P2): cargo-nextest; one database per test cloned from a template by our own fixture with the real roles; in-process HTTP tests through Tower. ADR: ADR-0180
- RUST-D28 (by: agent, P2): Pagination, sorting, merge patch, `ETag` and idempotency are small modules of `core`, written once and used by every feature, each with the tests the reference's record lists. The `axum-idempotent` crate is not used: the key row must be written in the business transaction (ADR-0068). ADR: none
- RUST-D29 (by: agent, P2; changed by consolidation, R14 and R16): The operator API (`/api/operator`, ADR-0190) and the backoffice assembly are a second router in the same binary (`app backoffice`), on its own host name, with the route-table test of ADR-0114: the public assembly serves nothing under `/api/operator`. Operators are a separate identity: the crate `platform/operators` owns the operator tables, the sign-in under `/api/operator/auth` and the operator sessions; it uses the primitives and the pure second-factor functions the `auth` crate exposes. Commands and operator routes call the same service functions with an explicit actor (ADR-0074, ADR-0113). ADR: ADR-0116, ADR-0190, ADR-0191 (shared)
- RUST-D30 (by: agent, P2): Webhook signatures are verified with the provider's scheme through a maintained crate (`svix` 2.11 or `standardwebhooks` 1.4, chosen when the adapter is built), never hand-written. ADR: none

P3

- RUST-D20 (by: agent, P3): Toolchain pinned exactly in `rust-toolchain.toml`, latest stable, no nightly. ADR: ADR-0181
- RUST-D23 (by: agent, P3): CI cache with `Swatinem/rust-cache`; cargo-chef in the image build; sccache only if measured time asks for it. ADR: ADR-0181
- RUST-D25 (by: agent, P3): `unsafe_code = "forbid"`; no audit of dependencies' `unsafe`. ADR: ADR-0181
- RUST-D27 (by: agent, P3): Requirement and case identifiers are module names in tests (`mod case_auth_012` for `CASE-AUTH-012`). Only `CASE-` identifiers appear in Rust tests; `CONF-` cases live in `conformance/`. ADR: ADR-0180
- RUST-D31 (by: agent, P3): Async runtime: Tokio, multi-thread. ADR: ADR-0171
- RUST-D32 (by: agent, P3; narrowed by consolidation, R10): Command line: `clap` 4.6 with derive, the counterpart of Typer. It offers the required set of `contract/commands.md` only (`migrate`, `seed`, configuration check, diagnostics, create the first operator, reset an operator's access, set maintenance, run a periodic task now, Argon2 benchmark), plus `serve`, `worker`, `backoffice` and `openapi`. It does not mirror the full catalog of ADR-0074: the operator API is the complete operations surface. The operator commands are `operators create` and `operators reset`, and `operators totp-code`, which exists only in development or under `contract/conformance.env`. Under the conformance settings the backend accepts a fixed TOTP secret for the operator the suite creates; a start-up check refuses those settings in production (RUST-R8). ADR: none
- RUST-D33 (by: agent, P3): Identifiers: `uuid` 1.29, `Uuid::now_v7()` behind one helper. ADR: ADR-0172
- RUST-D34 (by: agent, P3; `chrono` in question, RUST-Q15): Dates with `chrono`, decimals with `rust_decimal`. ADR: ADR-0172
- RUST-D35 (by: agent, P3): Password hashing with RustCrypto's `argon2` 0.6; OIDC with `openidconnect` 4.1. For the operators' second factor (ADR-0116): `totp-rs` 6.0 (MIT) for authenticator codes, `webauthn-rs` 0.6 (MPL-2.0, before 1.0) for passkeys. ADR: ADR-0176
- RUST-D36 (by: agent, P3): Rate limiting with counters in PostgreSQL, as ADR-0085; no in-memory limiter crate. ADR: ADR-0176
- RUST-D37 (by: agent, P3): Feature flags as a typed list in `core`, a route layer answering `404`, the existing `FLAG-CLEANUP` check extended to `.rs` files. ADR: none
- RUST-D38 (by: agent, P3): Renovate's `cargo` manager, with groups for OpenTelemetry and SQLx; the job engine and SQLx never merged automatically. ADR: ADR-0181
- RUST-D39 (by: agent, P3): Problem envelope as a small type of our own, codes generated from `contract/problem-codes.json`. ADR: ADR-0179

From consolidation (rulings of `RECONCILIATION.md`; each is a default the owner confirms)

- RUST-D40 (from consolidation, R1 and R20): The contract is the `contract/` folder with the file names of R1; the shared decisions are ADR-0120 to ADR-0125. This spec no longer defines `contract/encodings.md`, a root `emails/`, `docs/operations.md` as a contract, or a list of private objects in `docs/backends.md`: they are `contract/stored-formats.md`, `contract/emails/`, `contract/commands.md` and `contract/schema-exclusions/rust.txt`. `docs/backends.md` holds the parity table generated from the gap files. Changes RUST-D1, RUST-D4, RUST-D5, RUST-D6, RUST-D7.
- RUST-D41 (from consolidation, R3 and R4): The conformance suite runs on Vitest, not on Playwright's runner, in `conformance/`; its cases are `CONF-<AREA>-NNN`; the cases HTTP cannot see are `CASE-<AREA>-NNN` and each has a Rust test. Why: no browser is involved, and Vitest is already the repository's TypeScript unit runner. Changes RUST-D6, RUST-Q8.
- RUST-D42 (from consolidation, R6 and R7): The contract schema is `contract/schema.sql`, from `pg_dump --schema-only` on a pinned PostgreSQL version, normalized; a catalog snapshot script is the fallback if `pg_dump` output proves unstable. Stored formats are shared and proven by vectors; changing backend on live data is possible but not a supported feature. Changes RUST-D4, RUST-Q3, RUST-R2, RUST-R4.
- RUST-D43 (from consolidation, R8): "At least one error for a shape error, all errors for constraint violations" is the contract's own text. The Rust backend has no documented difference left on validation. Changes RUST-D12, RUST-Q6, RUST-R17.
- RUST-D44 (from consolidation, R9): Shared `.po` catalogs, own MiniJinja layout templates. Changes RUST-D14, RUST-Q9, RUST-R22.
- RUST-D45 (from consolidation, R10 and R11): Only the required command set. Jobs are shown outside the engine with the statuses `pending`, `running`, `succeeded`, `failed`, `canceled`, a boolean `stalled` on a running job whose worker is gone, and an opaque text identifier, so a job seen from outside has at least the fields `id`, `status`, `stalled` and `created_at` (a surface may add its own; the operator API does); the engine's own states are mapped in the task interface (ADR-0177). Changes RUST-D32, RUST-R5, RUST-R7.
- RUST-D46 (from consolidation, R12): On every pull request that touches the Rust backend, `contract/` or `conformance/`: the Rust tests, the document and client comparison, the schema comparison and the conformance suite. In the merge queue: one smoke journey on the Rust image (sign up, sign in, one item; one operator sign-in). Nightly: the full Playwright suite on the Rust image, non-blocking, reported. Mobile Maestro flows run on the reference only. This spec first ran the full end-to-end suite in the merge queue.
- RUST-D47 (from consolidation, R13): The Rust backend starts after Nest.js. The contract preparation is the spec CTR's work, done during the base's first steps; slice S0a is reduced to a dependency. Changes RUST-Q11.
- RUST-D48 (from consolidation, R14): Operators are a separate identity (ADR-0116): tables `operators`, `operator_credentials`, `operator_factors`, `operator_sessions`, `operator_invitations`, and `runtime_settings`, all in the contract schema; no session audience, no operator grant on an account, no admission check port in the `auth` crate, no second factor on accounts. Changes RUST-D29, slice S9, ADR-0176, ADR-0178.
- RUST-D49 (from consolidation, R17 and R19): The mobile additions to the contract are accepted as MOB (the mobile spec, not in the repository yet) lists them and are built in slice S8; route names stay proposals. The mobile framework record is ADR-0138; ADR-0101 is the end-to-end stack.
- RUST-D50 (from consolidation, R22 and R24): License additions (`Unicode-3.0`, `Zlib`) are dated amendments of ADR-0094 made with the first `Cargo.lock`. Instants have six fractional digits everywhere; cursor content, `ETag`, idempotency fingerprint and rate-limit key are opaque and private to this backend, so they are not compared. The rate-limit key is not in `contract/stored-formats.md` (R31).

From S0b

- RUST-D51 (by: agent, from S0b): A C toolchain on the machine (`cc`) is the one prerequisite of this backend that mise does not install; `setup:rust` stops with the name of the package when it is missing, and GitHub's runner images have it. Why: Rust links with the system's linker, and later crates compile C (mimalloc, the TLS provider). Alternative: a linker pinned by mise (zig), a tool no record covers. ADR: none
- RUST-D52 (by: agent, from S0b): The crate in `crates/core` is the package `app-core`. Why: a dependency named `core` hides Rust's own `core` library. ADR: none
- RUST-D53 (by: agent, from S0b): The environment is read by a small reader of our own (`crates/core/src/variables.rs`), not by the `config` crate. Why: `config` 0.15.27 reads `APP_PORT=true` as the port 1, takes `yes` and `on` for booleans, and copies the refused value into its error, three things `contract/settings.md` forbids; without its typed reading it would only copy a map. A value the contract does not describe is refused rather than guessed: an empty text (except in the `OTEL_*` variables, where empty is unset), a port above 65535, a number of seconds that is not finite. Addresses are parsed by the `url` crate, which follows the same standard as browsers, and the text is checked beside it: the crate repairs what a setting should refuse (`https:///host`, `/tenant/..`), and an origin compared with a browser's must be exact. Alternative: `config` with a parser of our own for every field. Changes RUST-D18. ADR: none
- RUST-D54 (by: agent, from S0b): Each backend has its own list of release flags, and the `FLAG-CLEANUP` check compares each with the comments of its folder; a comment outside every backend may name a flag of any. Why: a flag marks work unfinished in one backend, and the lists differ while one follows the other. Changes nothing in ADR-0089. ADR: none
- RUST-D55 (by: agent, from S0b): The kind of a fault of shape is read from the start of serde's message (`crates/core/src/extract/shape_faults.rs`), and a kind that is not in the table is `invalid`. Why: serde gives the kind nowhere else; the rest of the message may quote the value and is dropped, and a test shows each entry, so an update that words one otherwise fails. Alternative: an error type of our own in place of serde_json's, for every deserializer. ADR: ADR-0179
- RUST-D56 (by: agent, from S0b): Axum is built without its features `json`, `query` and `form`, and Clippy bans its `Path`. Why: their refusals are plain text that quotes the value; what is not compiled cannot be used by mistake. Alternative: a layer that rewrites every error response, which would hide where they come from. ADR: ADR-0179
- RUST-D57 (by: agent, from S0b): TLS to the database is rustls with `ring`, and trusts the certificates of the machine. It verifies the server with `sslmode=verify-ca` or `verify-full`, and with `require` when the address names a root certificate, as libpq does; not otherwise. Why: the list of certificates that crates embed is under CDLA-Permissive-2.0, which ADR-0094 does not accept, and `aws-lc-rs` needs more tools to build. Limit: an empty image (RUST-D24) must be given a certificate file. Alternative: accept that license. ADR: ADR-0178
- RUST-D58 (by: agent, from S0b): The program takes a command by its name (`app serve`) and by the arguments of `contract/commands.md` (`-m app.serve`). Why: the contract's arguments are those of a Python program, and every image must take them. Alternative: a script in the image that translates them, which an image with no shell cannot run. ADR: ADR-0171
- RUST-D59 (by: agent, from S0b): What hyper cannot parse as HTTP is answered by hyper, before the router: a `400`, `414` or `431` with no body and no `X-Request-ID`. RUST-R15 is about the requests that reach the router. Why: nothing sent is in these answers, and hyper has no hook to write them. Alternative: leave them to the proxy, which refuses most of them first. ADR: ADR-0083
- RUST-D60 (by: agent, from S0b): `APP_DATABASE_URL` is refused when it holds a parameter that SQLx does not read. Why: SQLx goes on without it, so a protection such as `channel_binding=require` would vanish unseen, and it logs the value, which may be a secret (`sslpassword`). Limit: harmless parameters of libpq, such as `connect_timeout`, are refused too, though the reference accepts them. Alternative: a list of those to drop. ADR: ADR-0172
- RUST-D61 (by: agent, from S0b): The logs are written by a small `tracing` layer of our own (`crates/core/src/logs.rs`), on standard error, with the reference's redaction rules, which take the `regex` crate. A refusal to start and a panic are lines of level `CRITICAL`, written whatever `APP_LOG_LEVEL` says. Why: `contract/settings.md` asks for standard error and for keys, level names and a `null` identifier that the JSON format of `tracing-subscriber` does not write. Changes RUST-D17, which said standard output. Alternative: that format, and another contract. ADR: ADR-0050
- RUST-D62 (by: agent, from S0b): Traces and metrics are exported in OTLP over HTTP (protobuf) by hyper with rustls and `ring`, on the program's runtime; `OTEL_EXPORTER_OTLP_PROTOCOL` chooses nothing else, as in the reference. An endpoint that holds a user or a password is refused at start, since hyper would not send them. The `OTEL_EXPORTER_OTLP_*TIMEOUT` variables, which the SDK reads to stop its retries, are read a second time outside the settings, to limit each request. Why: the exporter's usual client, `reqwest`, brings with its TLS a list of certificates under the license that RUST-D57 set aside. Alternative: accept that license; or no TLS towards the collector. ADR: ADR-0050
- RUST-D63 (by: agent, from S0b): A failed request is logged, and put on its span, by the type of its error and the place where `?` made it a `Failure`; the texts of the error and of its causes are written nowhere. Why: `contract/settings.md` and ADR-0050 forbid the message of an exception, which may quote a submitted value. Limit: the cause must be found from the place, and an error given a context is of the type `anyhow::Error`. Corrects ADR-0179, which sent the causes to the logs. Alternative: the texts, redacted by key names, which would let a value through. ADR: ADR-0179
- RUST-D64 (by: agent, from S0b): Only a span opened with the target `SPAN_TARGET` is recorded, and no log event is copied to a span. Why: a library's span, or one of `#[tracing::instrument]`, holds the arguments it is given. Alternative: record every span and remove what is known to be secret, which misses what is not known. ADR: ADR-0050
- RUST-D65 (by: agent, from S0b): The measures are `http.server.request.duration` (seconds, by method, route and status) and `db.client.connection.count` (by state), the names of OpenTelemetry's stable conventions. The reference's instrumentation still uses the older names, so a dashboard is not shared between the backends. Alternative: the older names. ADR: ADR-0050
- RUST-D66 (by: agent, from S0b): The texts of a library's event are not logged: its line keeps the event's name, its numbers and its booleans. A library is every target that does not start with the names of our crates (`app`, `app_core`…). Why: SQLx writes a wrong line of the password file and the errors of the server, which may quote a value, and the exporters write the value of a variable. Limit: the reason of a library's warning, such as the status a collector answered, is not in the logs. Alternative: a list of the events known to hold a value, which misses what is not known. ADR: ADR-0050
- RUST-D67 (by: agent, from S0b, to confirm): A request whose caller leaves before the answer has a span, but no measure and no access line. Why: it has no status, and choosing one is a decision on what a dashboard counts. Limit: the requests that callers abandon because they are slow are missing from the measures; the reference writes their line with the status 500. Alternative: a guard that records them when they are dropped, with a status to choose. ADR: ADR-0050

### Each backend decision of the base and its Rust counterpart

| Base record | In Rust | Where |
| --- | --- | --- |
| ADR-0006 FastAPI, ADR-0087 uvicorn | Axum on Tokio; shutdown by the public hook, no override | ADR-0171 |
| ADR-0007 PostgreSQL | Unchanged | — |
| ADR-0008 SQLAlchemy, ADR-0009 async and unit of work, ADR-0010 psycopg | SQLx (library, driver, pool); the same unit-of-work rules, two of them enforced by types | ADR-0172 |
| ADR-0011 Alembic, ADR-0075 production migrations | SQLx migrations, the same ten rules; schema compared with `contract/schema.sql` | ADR-0173, ADR-0121 |
| ADR-0081 roles | Unchanged; grants through a session variable | ADR-0173 |
| ADR-0084 identifiers | `uuid` crate, version 7, one helper | ADR-0172 |
| ADR-0003 organization, ADR-0047 style | Cargo workspace by level; pure `rules.rs`; bans by Clippy | ADR-0178 |
| ADR-0091 error policy, ADR-0083 error format | `Result<Outcome, Failure>`; codes from the shared registry | ADR-0179 |
| ADR-0012 uv, ADR-0013 Ruff, ADR-0014 mypy | Cargo, rustfmt and Clippy, the compiler | ADR-0181 |
| ADR-0017 to ADR-0019, ADR-0046, ADR-0070 to ADR-0073, ADR-0085, ADR-0107 | The `auth` crate, to the specification of ADR-0122 | ADR-0176 |
| ADR-0116 operator identity | The crate `platform/operators`: own tables, sign-in and sessions, on the `auth` crate's primitives and second-factor functions | RUST-D29, S9 |
| ADR-0044, ADR-0045, ADR-0054 | Same tables; `can()` as a pure function; an extractor returning `OrganizationContext` | RUST-R21 |
| ADR-0016 settings | JSONB typed by serde, merge patch on the raw document | ADR-0179 |
| ADR-0020, ADR-0041 email; ADR-0076 translation of emails | `lettre`, provider adapter, shared catalogs, own MiniJinja templates | RUST-D13, RUST-D14 |
| ADR-0052, ADR-0053 background work | Same contract; apalis after proof, or our own queue; neutral job statuses outside the engine | ADR-0177 |
| ADR-0055 to ADR-0059 files | `FileStorage` trait on `object_store`; same states and tasks | RUST-D15 |
| ADR-0060 to ADR-0064, ADR-0067 to ADR-0069, ADR-0111 | Same wire behavior; helpers in `core`; snake_case is serde's default for Rust field names | RUST-D28, ADR-0179 |
| ADR-0065, ADR-0066 | `reqwest` adapters with `backon`; webhook route, table and task | RUST-D16, RUST-D30 |
| ADR-0074 operations, ADR-0113 to ADR-0119, ADR-0190, ADR-0191 backoffice | The required `clap` commands and the operator API over the same services | RUST-D29, RUST-D32 |
| ADR-0077 audit, ADR-0079 retention | Same tables and SQL functions (shared schema); writers and purge tasks rewritten | S3, S6 |
| ADR-0080 start-up, health, shutdown | Same rules; the schema check is our own code | ADR-0171, ADR-0173 |
| ADR-0050 instrumentation | `tracing` and OpenTelemetry | RUST-D17 |
| ADR-0082 serving the frontend | Same rules, in the binary | RUST-D19 |
| ADR-0089 feature flags | Typed list and route layer | RUST-D37 |
| ADR-0030 to ADR-0032 tests | nextest, template clone fixture, same test server | ADR-0180 |
| ADR-0035 to ADR-0038, ADR-0043, ADR-0092 to ADR-0095 tooling and CI | Shared; Rust jobs added | below, ADR-0181 |
| ADR-0078, ADR-0094 security and licenses | OSV-Scanner, cargo-deny, Trivy with embedded dependency list | ADR-0181 |

### Repository, tasks and CI

- **Placement:** `backend-rust/` (workspace of ADR-0178, with the crate `auth` inside it), `contract/` at the root (the files of *Contracts*, owned by no backend), `conformance/` beside `e2e/`, the Rust email templates inside `backend-rust/`, `infra/docker/Dockerfile.rust` (ADR-0123).
- **mise tasks:** `BACKEND` selects the backend for `setup`, `dev`, `dev:api`, `dev:worker`, `migrate`, `seed`, `test`, `lint`, `e2e`, `build:image`, `conformance`, `compare:schema`, `compare:contract` (shared tasks, the same for every backend). This backend's own tasks, named `<task>:<backend>` as for every backend: `test:rust`, `test:unit:rust`, `lint:rust`, `db:revision:rust` (creates an up and down pair), `generate:openapi:rust`; and `sqlx:prepare`. The `typecheck` task is `cargo check` here.
- **lefthook:** `cargo fmt --check` on commit for staged `.rs` files; Clippy on push (it compiles, so it is too slow for a commit hook).
- **CI jobs,** selected by path as the others (ADR-0037, ADR-0102's `ci_plan.py`), named `<job> (<backend>)` as for every backend: `lint (rust)` (fmt, Clippy, `sqlx prepare --check`, cargo-deny, metadata test), `test (rust)` (nextest with the test PostgreSQL, case-coverage check), `image (rust)` (build, checks of ADR-0100, Trivy), `contract-compare (rust)` (ADR-0120, ADR-0174; both documents), `schema-compare (rust)` (ADR-0121, ADR-0173) and `conformance (rust)` (ADR-0124) with the Rust image. These run on every pull request that touches `backend-rust/`, `contract/` or `conformance/`, and join the aggregate check. In the merge queue: one smoke journey on the Rust image (sign up, sign in, one item; one operator sign-in). Nightly: the full Playwright suite (web and backoffice) on the Rust image, non-blocking, reported. Squawk, OSV-Scanner, zizmor and Betterleaks cover the new files by configuration; CodeQL waits for RUST-Q14.
- **The same Playwright tests:** the end-to-end stack takes the image as a parameter; nothing in `e2e/` knows which backend runs. The mobile Maestro flows run on the reference backend only.

### Honest cost, and when to pick this backend

Where Rust is slower to develop:

- **Compile times.** Minutes for a clean build, seconds to a minute for an incremental one; the feedback loop is longer than Python's reload.
- **More written code.** Every SQL statement, every outcome enum, every OpenAPI annotation is explicit. A CRUD feature is roughly twice the lines of the reference's (an estimate, not measured).
- **The borrow checker and async.** Lifetimes around transactions and `Send` bounds on handlers cost time, mostly at the start of a project and for people new to Rust.
- **Thin ecosystem in three places:** authentication (no framework; written in-house, ADR-0176), background jobs (young libraries, ADR-0177), administration interfaces (nothing like Django's admin or SQLAdmin; the backoffice of ADR-0113 is hand-written anyway). Email translation and OpenTelemetry are workable but less polished than in Python.
- **Fewer developers,** and fewer who have built a web backend in Rust: Rust is used by 18 % of Stack Overflow's 2026 respondents, far behind Python and TypeScript; job offers for Rust backends are few. For the owner's employability the value is different: a defensible, complete Rust design is rare.

What it buys: the compiler checks what Python needs tests and linters for (every outcome handled, queries matching the schema, no connection outside a block, no data race); one small static binary, a few tens of megabytes of memory, fast start; predictable latency with no garbage collector or interpreter lock, so CPU-heavy work runs in the request process.

Pick the Rust backend when the product's value is in computing (parsing, media, search, simulation, real-time streams, many concurrent connections), when hosting cost per instance matters, when the team already knows Rust, or when a desktop or embedded part in Rust will share its domain code. Pick FastAPI when speed of feature work matters most, when the product leans on Python libraries (data, language models), or when the team is new to Rust. Most projects started from this foundation are in the second group.

## Rejected alternatives

- Loco: rejected because its batteries (SeaORM, JWT, its own jobs and mailers) replace contracts the foundation already fixed (ADR-0171).
- Actix Web, Salvo, Poem, Rocket: rejected for a smaller share, their own middleware model, or slow maintenance (ADR-0171).
- Diesel, SeaORM, tokio-postgres with generated code: rejected because the schema is given and the job engines share SQLx's transactions (ADR-0172).
- One shared SQL migration set: not adopted now because it changes the base; recorded in ADR-0121 as the option to take if the owner prefers one schema history; put to the owner (RUST-Q4).
- Contract-first with generated Rust stubs: rejected because the generator is beta and lacks unions and nullable types (ADR-0174).
- Serving the reference document without generating one: rejected because a derived Rust project could no longer generate its contract (ADR-0120, ADR-0174).
- Playwright's runner for the conformance suite (this spec's first proposal): replaced by Vitest, because no browser is involved (ADR-0124).
- Jinja template files shared by every backend (this spec's first proposal): replaced by shared catalogs and per-backend layouts, because Nest.js uses React Email (RUST-D14).
- An operator as an account holding a grant, with a session audience (the draft this spec first followed): replaced by a separate operator identity (ADR-0116).
- The full command catalog of ADR-0074 in Rust: replaced by the required set, because the operator API is the operations surface (RUST-D32).
- `axum-login` and `tower-sessions`, a Rust authentication framework, an identity server: rejected because none provides the contract, or it changes the foundation (ADR-0176).
- A broker, or sharing Procrastinate's tables: rejected as in ADR-0053, and for lack of any Rust client (ADR-0177).
- One crate with modules: rejected because nothing checks module layering (ADR-0178).
- Business outcomes in `Err`: rejected because `?` would carry them upward unseen (ADR-0179).
- `#[sqlx::test]`: rejected because it re-runs migrations per test and uses one role (ADR-0180).
- A distroless or Debian image: rejected by ADR-0100's criterion (ADR-0181).

## Slices

Feature flag: none. The Rust backend is a separate folder and image that no project runs until it is chosen; each slice is safe on `main` because nothing else depends on it. Order mirrors the steps of the base's own work; each slice ends with its Rust CI jobs green and its proofs passing, and removes its entries from the gaps file. The Rust backend starts after the Nest.js backend; the mobile and operator routes are its last slices and stay declared gaps until then.

| Slice | Behavior | Requirements | Safe on main | PR | Report | Status |
|---|---|---|---|---|---|---|
| RUST-S0a | No work in this spec any more: depends on CTR. The `contract/` files, the explicit names, the end-to-end stack parameterized by image and the first cases of `conformance/` are made by the spec CTR during the base's first steps. This slice is only the check that they exist and pass on the reference before S0b starts | RUST-R1, RUST-R3 | Nothing merged | | none | todo |
| RUST-S0b | Empty shell: workspace, toolchain, lints, cargo-deny, `core` (settings, flags, clock, identifiers, telemetry, JSON logs), `app serve` with `/healthz`, `/readyz`, problem documents for every framework error, security headers, the built frontend; `app migrate` with the identity table and the two roles; start-up check; ordered shutdown; the test database fixture; the image and its scan; mise tasks and CI jobs; `contract-compare (rust)`, `schema-compare (rust)` and `conformance (rust)` running with a gaps file that lists everything not built; `contract/schema-exclusions/rust.txt`; the proof that `pg_dump` output is stable enough to compare (else the catalog script of ADR-0121) | RUST-R6 to RUST-R10, RUST-R13 to RUST-R15, RUST-R25 to RUST-R31 | Usable alone | | [report](../reports/2026-12-25-1256Z_none_rust-workspace.md), [report](../reports/2026-12-25-1403Z_none_rust-core.md), [report](../reports/2026-12-25-1514Z_none_rust-serve.md), [report](../reports/2026-12-25-1630Z_none_rust-telemetry.md) | in review |
| RUST-S1a | The task mechanism: the nine-point proof of ADR-0177, the engine or the fallback behind the interface, the worker command with its start-up checks and shutdown, stalled-job recovery, the mapping of the engine's states to the neutral job statuses, retention registry | RUST-R12, RUST-R9 | Usable alone | | none | todo |
| RUST-S1b | Unit-of-work helper with its four proofs; `GET /api/config`; email through the outbox with the shared catalogs of `contract/emails/` and the Rust layout templates, Mailpit | RUST-R11, RUST-R22 | Usable alone | | none | todo |
| RUST-S1c | The `auth` crate, first path: its migration series, tables, sign-up, completion, sign-in, sign-out, session and CSRF contracts, Argon2 with semaphore and benchmark; the personal organization and `profiles`; the stored-format vectors of `contract/auth-vectors.json` and the sign-in with an account from the reference's seed | RUST-R4, RUST-R18 to RUST-R20 | Usable alone | | none | todo |
| RUST-S2 | Accounts completed: reset, email change, sign out everywhere, re-authentication, rate limiting, OIDC adapter with its negative cases, account settings with optimistic locking, the consumer project and its upgrade test | RUST-R16, RUST-R18, RUST-R19 | Usable alone | | none | todo |
| RUST-S3 | Organizations: memberships, roles, `can()`, the organization extractor with the generic non-member test, the flows of C11, the audit log with its privilege tests | RUST-R21, RUST-R14 | Usable alone | | none | todo |
| RUST-S4 | The example feature: `items` with pagination, sorting, merge patch, `ETag`, idempotency keys, the query-count trace test, the seed command | RUST-R16, RUST-R17 | Usable alone | | none | todo |
| RUST-S5 | Files: `FileStorage`, local and S3 implementations, contract tests against SeaweedFS, attachments | RUST-R23 | Usable alone | | none | todo |
| RUST-S6 | Data and privacy: account deletion and export, inactive accounts, every purge of the retention registry; the marker test on logs and spans | RUST-R25 | Usable alone | | none | todo |
| RUST-S7 | Ready for production: provider email adapter, webhook reception, the required command set checked against `contract/commands.md`, sampling, nightly scan; the gaps file holds only the mobile and operator entries | RUST-R5, RUST-R24, RUST-R3 | Usable alone | | none | todo |
| RUST-S8 | The mobile additions to the contract, after the reference (ADR-0107, ADR-0111, ADR-0135), each with its `CONF-` case, or a `CASE-` where HTTP cannot see it (the token absent from logs, span attributes, start-up refusals): bearer issuance route, `404` while its setting is off; bearer transport on every authenticated route (`401` with `WWW-Authenticate: Bearer`, cookie and bearer together refused with `400`, a token refused on the other transport, never logged); lifetimes per transport (idle 90 days, absolute one year, a start-up refusal when idle exceeds absolute), a sensitive change ends other sessions and keeps the current token; the CSRF rule for a request with no `Origin` and no cookie; the column `sessions.client_name`; the version gate (`App-Platform`, `App-Version`, the `mobile` object of `GET /api/config`, `403 app_update_required` except on `GET /api/config` and sign-out, start-up refusal); provider sign-in for the application (PKCE start, second ending of the callback, exchange route); the two `/.well-known/` routes built from settings, `404` when unset, served before the web fallback; `App-Platform` and `App-Version` on spans and metrics. Push is reserved, not built. Route names follow the reference | RUST-R1, RUST-R18, RUST-R25, RUST-R27 | Usable alone | | none | todo |
| RUST-S9 | The operator side, after the reference (ADR-0113 to ADR-0119, ADR-0190, ADR-0191), in two steps. **First, the minimum:** the `backoffice` assembly on its own host name serving only `/api/operator`, the health addresses and the backoffice's built files; the request rules (`Sec-Fetch-Site: same-origin` on every request, Origin check and custom header, no CORS, optional `OPERATOR_ALLOWED_NETWORKS`, rate limits per operator); the operator identity with its five tables and its sign-in under `/api/operator/auth` (invitation with link and enrollment code, password, TOTP with `totp-rs`, recovery codes, fresh proof, cookie `__Host-operator-session`, never a bearer token, no recovery by email); roles and capabilities, `can()` with an operator as actor, the last-`lead` rule; `ops.*` and `access.*` audit events; the manifest, `GET /api/operator/config`, the session route with capabilities, `available_operations`; the modules sign-in, operators, accounts and health; the OpenAPI extensions `x-operator-capability` and `x-operator-operation`; the document compared with `contract/openapi-operator.json`; the operator identifier and capability on spans and logs, a counter per operation; the read route `GET /api/operator/audit-events` (never a gap once this step exists); the commands `operators create` and `operators reset`; `operators totp-code`, only in development or under `contract/conformance.env`; and, under `contract/conformance.env`, the fixed TOTP secret accepted for the operator the suite creates, refused in production by a start-up check. **Then, module by module, each a declared gap left out of the manifest until built:** passkeys with `webauthn-rs`; `runtime_settings`, maintenance (`503`) and announcement with the `maintenance` and `announcement` fields of `GET /api/config`; jobs, emails, webhooks and files in engine-neutral shapes; CSV export; the other modules of the BKO spec | RUST-R1, RUST-R2, RUST-R7, RUST-R15, RUST-R25 | Usable alone | | none | todo |

### Slicing rationale

The order of the base's own work is kept because it is the order of risk: tooling first, then once through transaction, job, email and session. Two things differ. S0a comes before any Rust and is no longer this spec's work: the contract files and the conformance suite must exist and pass on the reference, or the Rust backend has nothing to be measured against; the spec CTR makes them during the base's first steps. And S1a puts the job engine's proof first among the Rust features, because it is the decision most likely to change (ADR-0177) and everything after it enqueues. From S0b on, the comparison jobs run on every pull request with a gaps file that starts full and shrinks; a slice is done when its entries are gone. S8 and S9 come last because the reference builds the mobile and operator routes late; S9 is cut in two so a project can have a working backoffice (sign-in, operators, accounts, health) before every module exists.

## Contracts

Shared, language-neutral, owned by no backend. They are defined and made by the spec CTR (`CTR-backend-neutral-contract.md`) during the base's first steps; this spec only uses them. Names as in R1:

- `contract/openapi.json`: the public API document, generated by the reference backend, committed, with operation identifiers `<resource>_<action>` and explicit schema names.
- `contract/openapi-operator.json`: the operator (backoffice) API document, under `/api/operator`.
- `contract/releases/`: schemas of released application versions kept for ADR-0111.
- `contract/problem-codes.json`: public codes, status, problem type, title, parameter schemas; validation codes defined by constraint; codes for malformed JSON, unsupported media type and unknown query parameter.
- `contract/behavior-cases.md`: the rules OpenAPI cannot express, each with an identifier, including the proofs HTTP cannot see (`CASE-<AREA>-NNN`) and the validation rule of R8.
- `contract/stored-formats.md` and `contract/auth-vectors.json`: stored formats to the byte with their test vectors: PHC hashes, token encoding and hashing, TOTP secret protection and recovery codes, status values, JSONB shapes, audit codes.
- `contract/schema.sql`: the contract schema (from `pg_dump`, normalized), operator tables and `runtime_settings` included. `contract/schema-exclusions/rust.txt`: the objects private to the Rust backend (SQLx's bookkeeping tables, the job engine's objects).
- `contract/settings.md`: environment variable names, types, defaults. `contract/commands.md`: the required command set. `contract/conformance.env`: the test settings every backend honors under the suite (short lifetimes, small windows).
- `contract/emails/`: gettext `.po` catalogs and, per email, its message identifiers, named values and link form.
- `conformance/`: the black-box suite (TypeScript, Vitest); it is code, not contract data. It needs two helpers this backend provides: the command that creates an operator, and `GET /api/operator/audit-events`, both from RUST-S9; until then the cases that need them are declared gaps, and the Rust tests cover the audit rules (R33).
- Log keys and the rest of the process interface (ADR-0123). Constraint and index names follow the one naming convention of ADR-0121.

What this backend adds to shared places:

- `backend-rust/conformance-gaps.toml` (S0b): the case or operation, a reason and an end date per gap. `docs/backends.md` shows the parity table generated from the gap files.
- The Rust lines of the license amendments to ADR-0094 (S0b).

Rust's own:

- `backend-rust/openapi.generated.json` and `backend-rust/openapi-operator.generated.json` (S0b, S9), build outputs that are ignored by git, never committed (R46), and exist only to be compared: the schemas kept per released application version are `contract/openapi.json` and `contract/releases/` in every project. `backend-rust/.sqlx/` (S0b), `backend-rust/migrations/` and `crates/auth/migrations/` (S0b, S1c), the email layout templates (S1b).
- The task interface `tasks::enqueue(tx, task, arguments)` (S1a); the unit-of-work helper (S1b); the ports of the `auth` crate (S1c); the `FileStorage` trait (S5).

## Test plan

| Requirement | Level(s) | Tests |
|---|---|---|
| RUST-R1 | integration | Two blocking gates for both documents, after normalization: generated client identical, and no oasdiff difference; router walk equals the document's operations |
| RUST-R2 | integration | Schema comparison with `contract/schema.sql`; the rights test of ADR-0081 and the log foreign-key inspection as `CASE-DB-` tests of this backend (the suite never reads the database) |
| RUST-R3 | e2e | Conformance suite on the Rust image on every pull request; case-coverage check on the JUnit report (every `CASE-` has a Rust test); an expired or undeclared gap fails; one smoke journey in the merge queue; full Playwright nightly |
| RUST-R4 | integration | The vectors of `contract/auth-vectors.json`; sign-in with an account from the reference's seed |
| RUST-R5 | integration, e2e | Settings struct against `contract/settings.md` (no unknown, none missing); commands compared with `contract/commands.md` (names, arguments, exit codes, `--json` shape); log line schema test |
| RUST-R6 | integration | Comparison jobs fail on an undeclared difference (seen failing once) |
| RUST-R7 | integration | Each subcommand starts from the image |
| RUST-R8 | integration, e2e | Behind and other project by `conformance/process/`; ahead and no identity, for each series, in the Rust tests; unsafe production settings refused, as `CASE-PROC-` tests |
| RUST-R9, RUST-R10 | e2e | The shutdown case of `conformance/process/` on the final image; probe behavior with the database stopped |
| RUST-R11 | integration | The four proofs of ADR-0009, including the transaction-span trace test |
| RUST-R12 | integration | The nine points of ADR-0177 against the real engine; a compile-fail test that `enqueue` needs the block's connection |
| RUST-R13 | integration | `sqlx prepare --check`; a deliberately wrong column fails the build |
| RUST-R14 | integration | Rights test both directions; application role cannot alter, drop, or change a log line |
| RUST-R15 | unit, integration | Registry generation; router walk for framework errors; allow-list test with a marker value |
| RUST-R16, RUST-R17 | unit, integration, e2e | Each record's listed tests on `items`; cursor parsing and merge as unit tests; `ETag` through the real proxy; validation cases of the suite: one shape fault at a time, constraint errors compared as a set |
| RUST-R18, RUST-R20 | unit, integration, e2e | The security suite: black-box part in `conformance/`, the named cases in the crate; OIDC negative cases against the mock provider; burst of sign-ins under the memory limit |
| RUST-R19 | integration | Metadata test; consumer project from the packaged crate; upgrade test |
| RUST-R21 | unit, integration | `can()` as pure tests; generic non-member test over every organization route; concurrent last-owner change |
| RUST-R22 | integration, e2e | Rollback leaves no email; every message identifier of `contract/emails/` used by a template exists in the catalogs; the conformance suite reads each email in Mailpit and checks recipient, language, subject and the exact link form |
| RUST-R23 | integration | Storage contract tests on local and SeaweedFS; the proofs of RUST-S5: reusing an upload address after completion changes nothing served; a slow upload and the cleanup of stale uploads cannot both win; an oversized upload is cut mid-stream; reconciliation counts without deleting |
| RUST-R24 | integration | Adapter against a mock server: slow response, `429` with `Retry-After`, `503` then success, one byte per second abandoned; signed webhook fixtures |
| RUST-R25 | integration | In-memory exporter; marker test; log fields |
| RUST-R26 | unit, integration | Flag off answers `404`; `FLAG-CLEANUP` check on `.rs` |
| RUST-R27 | integration, e2e | Caching and fallback table; headers on every response |
| RUST-R28 to RUST-R30 | integration | Metadata test, lints and scans, each seen failing once |
| RUST-R31 | e2e | Clean-machine run of the tasks in CI |

## Closing

## Consolidation notes

The R and H numbers, and "section H", refer to `RECONCILIATION.md`, a file that is not in the repository.

- final check: two blocking gates (identical client and no oasdiff difference) in RUST-R1, RUST-D2 and the test plan, R29; gap operations absent until built, R28.
- final check: the rate-limit key is private, not a stored format (RUST-D50, Contracts), R31.
- final check: the generated documents in `backend-rust/` are build outputs, never committed, R46.
- final check: the rights and log foreign-key tests are `CASE-DB-` tests, not in the suite, R44; start-up refusals and shutdown placed per R50.
- final check: RUST-S9 names the audit read route and separates the three operator commands from the fixed TOTP secret, R33, R34, R35.
- final check: task `test:unit:rust` (suffix form), R10; "stored data portable" made precise, R7.
- final check: RUST-S8 aligned with the Contracts of MOB (the mobile spec, not in the repository yet) (start-up refusal on lifetimes, the routes exempt from the version gate, `404` when the association settings are unset, `CASE-` where HTTP cannot see), R17, R32.
- final check: RUST-S9 names the `maintenance` and `announcement` fields, R40, and the operator observability of BKO-R53.
- section H: RUST-D45 says a job has "at least" the four fields, H1.
- section H: RUST-D2 says `app` is a working name; the final executable name is the one of `contract/commands.md`, H2.
- section H: CI jobs named `<job> (rust)` (`lint (rust)`, `test (rust)`, `image (rust)`, `contract-compare (rust)`, `schema-compare (rust)`, `conformance (rust)`); `conformance` and the compare tasks are shared tasks, no longer listed as this backend's own, H5.
- section H: the generated documents are `backend-rust/openapi.generated.json` and `backend-rust/openapi-operator.generated.json`, H6.
- section H: the extra storage commands are removed from RUST-S5; only the required set exists, H10.
- section H: RUST-Q13 uses the one wording on setting names, H11.
