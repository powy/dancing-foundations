# ADR-0171: Rust web framework: Axum, on Tokio and Tower

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Backend
- **Related:** spec decision RUST-D2. The Rust counterpart of ADR-0006 (FastAPI) and ADR-0087 (uvicorn)

**What is decided.** Which HTTP framework the Rust backend is written with, which async runtime runs it, and how the server is started and stopped. In Rust the framework and the server are one library, so ADR-0006 and ADR-0087 have one counterpart here.

Versions and download counts were read on crates.io on 2026-12-14; the current stable Rust is 1.100.1 (2026-11-27), edition 2024.

| Option | Latest release | Downloads, last 90 days | Pros | Cons |
| --- | --- | --- | --- | --- |
| **Axum (chosen)** | 0.8.9 (2026-04-14) | 204 million | Written by the Tokio team; by far the most used; handlers are plain async functions and middleware is Tower's, shared with hyper, tonic and reqwest, so nothing is specific to the framework; shutdown is a public function taking a future, which fits ADR-0080 exactly; most examples, answers and agent knowledge | Still 0.x: a breaking release about once a year (0.9 is in preparation on `main`); no batteries: OpenAPI, validation, sessions and jobs are assembled, as with FastAPI; compile errors on handler signatures are hard to read |
| Actix Web | 4.23.0 (2026-12-12) | 15 million | Stable 4.x line since 2022, released actively; very fast; mature | Its own middleware and extractor system, not Tower's, so less reuse; smaller and shrinking share; its runtime model (one single-threaded runtime per worker) makes some shared-state code different from the rest of the ecosystem |
| Loco | 1.4.0 (2026-11-30); 1.0 in July 2026 | 0.2 million | "Rails for Rust", built on Axum: generators, jobs, mailers, authentication and an ORM included; the fastest start for one product | It chooses SeaORM, JWT authentication and its own job and mailer layers: each conflicts with a contract the foundation already fixed (opaque sessions of ADR-0018, enqueue in the business transaction of ADR-0052, the schema of the reference); small user base; the foundation would use it as a thin layer over Axum and fight the rest |
| Salvo | 1.3.0 (2026-12-07) | 1.1 million | OpenAPI built in; HTTP/3; active | Small community, mainly one maintainer; few examples; 2.0 already in release candidate |
| Poem | 3.1.12 (2025-07-28) | 1.0 million | `poem-openapi` is the cleanest code-first OpenAPI in Rust | No release for about 17 months: a maintenance risk for a foundation |
| Rocket | 0.5.4 (2026-11-19); 0.6 in release candidate | 2.2 million | Pleasant to write; request guards | Slow release history (0.5 took years), a small maintainer group, its own ecosystem; its news page has been silent since 2023 |

**Justification, by the owner's criteria.**

- **Employability.** Axum is what a Rust backend job most likely uses in 2026: its recent downloads are more than ten times those of Actix Web, and its building blocks (Tokio, Tower, hyper) are the ones every other Rust network library uses, so the knowledge transfers. Downloads count builds, not teams, and no reliable Rust job survey by framework was found; the ratio is still large enough to decide.
- **Dynamism.** Axum is the current default of the ecosystem and is maintained by the runtime's own team. Loco is the "more modern" option in spirit, and the honest answer is that its batteries do not fit: the foundation's value is its own contracts (sessions, transactional enqueue, error policy), which Loco replaces with different ones.
- **Flexibility.** Axum imposes no structure, no ORM and no session model. That is a cost for one product and the right property for a foundation that already decided those things (ADR-0003, ADR-0018, ADR-0052).

It is the same reasoning as ADR-0006: FastAPI over Django for the base, Axum over Loco here, and for the same reason. The comparison is redone the same way if a project wants a complete product framework and does not need the other frontends unchanged.

**The 0.x version.** Axum has not reached 1.0, and neither has Tower (0.5.3). In the Rust ecosystem this is common for mature crates and means "breaking releases are allowed", not "experimental". The risk is contained the usual way: exact versions in `Cargo.lock`, upgrades proposed by Renovate one at a time (ADR-0038), and handlers kept thin, so an upgrade touches the edge only. Actix Web's stable 4.x is a real advantage on this single point.

**Runtime: Tokio.** Not a real choice: Axum, SQLx, reqwest, `object_store` and the OpenTelemetry exporters all run on Tokio (1.54.2; long-term-support lines 1.51 until March 2027 and 1.53 until September 2027). The multi-thread runtime is used. Alternatives (`async-std`, discontinued; `smol`) would cut the project off from these libraries.

**What ADR-0009's rules become.** Async end to end is the only mode in this stack; the rules that matter stay, checked differently.

| Rule of ADR-0009 | In Rust |
| --- | --- |
| No external I/O inside an open transaction | Same rule; the unit-of-work helper opens a transaction span, and the same trace test proves it (ADR-0172) |
| No blocking call on the event loop | `tokio::task::spawn_blocking` for blocking or CPU-heavy work (Argon2, ADR-0176); Clippy bans `std::thread::sleep`, `std::fs` and blocking clients in async code through `disallowed-methods` (ADR-0181) |
| Implicit loading forbidden | Does not exist: SQLx has no lazy loading |
| A lock held across an `await` | New in Rust: Clippy's `await_holding_lock` is denied |
| Pool with explicit size and timeout | `PgPoolOptions` with `max_connections` and `acquire_timeout` set from configuration |

**Server and shutdown (the counterpart of ADR-0087 and ADR-0080).** No override of an internal method is needed, which is the one place where the Rust backend is simpler than the reference.

1. One binary, `app` (the working name used in this text and in the other Rust records; the final name is the executable name of `contract/commands.md`, fixed by CTR-S3 from the FastAPI image and shared by every image), with subcommands: `serve` (the API and the built frontend), `worker`, `backoffice` (ADR-0114), `migrate`, `openapi`, and the required command set of `contract/commands.md` (not the full catalog of ADR-0074: the operator API is the complete operations surface). One image, several commands, as in the base. Environment variable names, `/healthz` and `/readyz`, the shutdown order and the JSON log keys are the one process interface of ADR-0123.
2. On `SIGTERM`, the application's own task sets readiness to "not ready" and tells open streams to close, waits the draining delay, then completes the future given to `axum::serve(...).with_graceful_shutdown(...)`. Requests in progress finish within a timeout the application enforces (Axum has no setting for it); then the HTTP clients and the pool are closed.
3. One process per container. Tokio uses every core the container is given, so there is no `--workers` question.
4. Timeouts in code: request body size limit, header read timeout, keep-alive shorter than the proxy's (ADR-0087 rule 4), through `tower-http` layers (0.7.1) and hyper's server builder.
5. Forwarded headers are trusted only from the configured proxy addresses (ADR-0085 rule 6); one extractor returns the client address.
6. The shutdown test of ADR-0080 (on a real process: `/readyz` fails before connections are refused, an open request completes) is in the conformance suite, so it is the same test for every backend (ADR-0124).

**Middleware order,** outermost first: request identifier, trace span with the route template, host-name check (ADR-0114), security headers, body limit, application version gate (ADR-0111), then per-route layers: session, CSRF, organization context, feature flag. The backoffice assembly has its own per-route layers in place of these: the `Sec-Fetch-Site: same-origin` check on every request, the operator session (a separate table and cookie, never a bearer token; ADR-0116), CSRF, capability. The version gate is on the public assembly only. The order is written once, in each assembly, and one test asserts it by its effects (a refused host gets a response with a request identifier and security headers).

**Desktop later (the multiplatform criterion).** Tauri 2 (2.13.1) builds desktop applications, and iOS and Android ones, around a Rust core. A desktop shell for the web frontend can then call the same HTTP API, and a project that wants offline logic can reuse this backend's pure crates (`domain`, the contract types) in the Tauri process, since both are ordinary Cargo crates. That reuse is an inference from how Cargo works, not something tested here, and it is not a reason to pick Rust by itself: the mobile application is React Native (ADR-0138), and the desktop shell planned for later wraps the web application and uses the bearer transport (ADR-0137).

**What would change this decision.** Axum being abandoned by the Tokio team, or a 1.0 that drops Tower. Handlers are functions over extractors and the services know nothing of HTTP, so a move to Actix Web would rewrite the edge (routes, extractors, middleware), not the services.

**Depends on:** ADR-0006, ADR-0009, ADR-0038, ADR-0074, ADR-0080, ADR-0082, ADR-0085, ADR-0087, ADR-0111, ADR-0114, ADR-0116, ADR-0123, ADR-0124, ADR-0125.

## Sources

- [Rust release announcements (1.100.1, 2026-11-27)](https://blog.rust-lang.org/)
- [axum on crates.io](https://crates.io/crates/axum) and [repository](https://github.com/tokio-rs/axum)
- [axum, graceful shutdown](https://docs.rs/axum/latest/axum/serve/struct.Serve.html#method.with_graceful_shutdown)
- [actix-web on crates.io](https://crates.io/crates/actix-web)
- [Loco](https://loco.rs/) and [loco-rs 1.0.0](https://docs.rs/crate/loco-rs/1.0.0)
- [poem on crates.io](https://crates.io/crates/poem), [salvo](https://crates.io/crates/salvo), [rocket](https://crates.io/crates/rocket), [Rocket news page](https://rocket.rs/news/)
- [Tokio, releases and LTS policy](https://github.com/tokio-rs/tokio)
- [tower](https://crates.io/crates/tower) and [tower-http](https://crates.io/crates/tower-http)
- [State of Rust survey 2025 (published 2026-03-02)](https://blog.rust-lang.org/2026/03/02/2025-State-Of-Rust-Survey-results/)
- [Stack Overflow Developer Survey 2026, languages](https://survey.stackoverflow.co/2026/technology/data/languages) (Rust used by 18.0 % of respondents)
- [Tauri 2](https://v2.tauri.app/)

## Consolidation notes

Changed on 2026-12-14 to follow the rulings of `RECONCILIATION.md`, a file that is not in the repository.

- **R20:** ADR-0170 became ADR-0125 and ADR-0175 became ADR-0124.
- **R19:** the mobile framework record is ADR-0138 (it was cited as ADR-0101, which is the end-to-end stack).
- **R10:** the binary offers the required command set of `contract/commands.md`, not the full catalog of ADR-0074; the process interface is ADR-0123.
- **R14:** the backoffice assembly's layers use the operator session, a separate table and cookie; no session audience.
- **R25:** the desktop shell uses the bearer transport (ADR-0137).
- **R26, not changed here:** "keep-alive shorter than the proxy's (ADR-0087 rule 4)" is kept as written; the rule looks reversed against usual guidance. This record follows whatever ADR-0087 ends up saying.
- section H of that file: `app` is the working name of the executable; the final name is the one of `contract/commands.md`, H2.
