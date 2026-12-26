# ADR-0178: Rust code organization: a Cargo workspace, one crate per module of the three levels

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Repository and project structure
- **Related:** spec decision RUST-D8. The Rust counterpart of ADR-0003 (levels and boundaries) and ADR-0047 (code style)

**What is decided.** How the three levels of ADR-0003 (`core`, `platform`, `features`, plus `workflows`) are laid out in Rust, and what enforces "features never import each other" in place of Import Linter. A *crate* is Rust's unit of compilation and of dependency: a crate can use only the crates its `Cargo.toml` names. A *workspace* is a set of crates built together with one lockfile.

| Option | Pros | Cons |
| --- | --- | --- |
| **A workspace with one crate per module: `core`, `auth`, one per platform capability, one per feature, `workflows`, `app` (chosen)** | The boundary is the compiler's: a feature crate that does not list another feature cannot import it, and Cargo refuses any cycle; a crate's public items are its `api.py`, everything else is private by default; only changed crates and their dependents are rebuilt, which matters for Rust's compile times; removing a feature is deleting a folder and one line | One `Cargo.toml` per module; types shared by two crates must live below both (Rust's orphan rule forbids implementing a foreign trait for a foreign type); a little more ceremony for a very small feature |
| One crate, the levels as modules (`src/core/`, `src/platform/`, `src/features/`) | The same tree as the Python backend; the least setup | Inside one crate nothing stops `features::items` from using `features::billing`: visibility is per crate, and no maintained tool checks module layering (cargo-modules only detects cycles and orphans); every change rebuilds the whole crate |
| A few large crates: `core`, `auth`, `platform`, `features`, `app` | Fewer manifests; the level rule is still the compiler's | The rule that matters most, feature against feature, is back inside one crate and unchecked |

**Justification.** ADR-0003 asks for boundaries "enforced by tooling rather than hoped for". In Python that needs Import Linter; in Rust the dependency list of a crate already is that tool, provided each module that must not be imported freely is its own crate. No dedicated layering tool was found for the single-crate layout (checked 2026-12-14), so the first option is also the only one with a real check. The cost, one manifest per module, is small and mostly generated from a template.

## Layout

```
backend-rust/
  Cargo.toml              workspace: members, [workspace.dependencies], [workspace.lints]
  Cargo.lock
  rust-toolchain.toml     the pinned toolchain (ADR-0181)
  clippy.toml  deny.toml  rustfmt.toml  .sqlx/
  migrations/             the application's series (ADR-0173)
  crates/
    core/                 config, pool and unit of work, identifiers, clock, problem registry,
                          email transport, FileStorage trait and adapters, telemetry, HTTP client helper
    auth/                 the authentication crate (ADR-0176): own version, own migrations, ports
    platform/
      organizations/      memberships, OrganizationContext, can()
      accounts/           profiles, settings, terms acceptance
      audit/              audit_events and its writer
      files/              files table, upload routes, cleanup tasks
      tasks/              the task interface and its engine adapter (ADR-0177)
      operators/          operator identity: own tables, sign-in, sessions, roles and
                          capabilities (ADR-0116, ADR-0117), when the backoffice is built
    features/
      items/              routes.rs service.rs rules.rs queries.rs schemas.rs
    workflows/            orchestration spanning several features, when needed
    app/                  the binary: assemblies (public, backoffice), worker, CLI, the two OpenAPI documents
  templates/emails/       the Rust layout templates of emails (texts come from contract/emails/)
  conformance-gaps.toml   dated gaps (ADR-0125)
  tests/                  workspace-level tests: boundaries, schema, route tables
```

The level is a folder, as in the base, so it is visible in the tree.

## Rules

1. **Allowed dependencies,** each folder using only those below it: `app` → `workflows` → `features/*` → `platform/*` → `core`. `auth` depends on no crate of the workspace, only on published crates: it must be installable elsewhere (ADR-0072, ADR-0073). Platform crates may use each other, without cycles, which Cargo guarantees. `platform/operators` is the one workspace crate, besides `app`, that uses `auth`: it takes its password and token primitives and its pure second-factor functions, and owns the operator tables, the sign-in under `/api/operator/auth` and the commands `operators create`, `operators reset` and `operators totp-code` (the last only in development or under `contract/conformance.env`). An operator is never an account, so nothing in `auth` knows this crate.
2. **The rule is checked twice.** By Cargo, for what a crate can reach. And by one test that reads `cargo metadata` and fails if a manifest breaks rule 1 (a `features/*` crate naming another, `core` naming a workspace crate, `auth` naming one). Without the test, a wrong line in a manifest would compile.
3. **Public interface.** What a crate exports from `lib.rs` is its interface; the lint `unreachable_pub` and `missing_docs` apply to `auth` and `platform/*`, the counterpart of the docstring rule on `api.py` (ADR-0047). Row types (`sqlx::FromRow` structs), queries and routers' internals stay private; public functions return plain structs and outcome enums (ADR-0179), never a row type.
4. **Inside a feature:** `routes.rs` (handlers: parse, call, map outcomes), `service.rs` (the unit of work and the order of steps), `rules.rs` (pure functions over plain data, no `async`, no I/O), `queries.rs` (SQL), `schemas.rs` (request and response types). A small feature may keep fewer files; a complex one splits by use case (ADR-0003).
5. **Functional core.** `rules.rs` holds the business decisions as pure functions; services decide, then write (ADR-0091 rule 3). Rust helps here without a rule: values are immutable unless declared `mut`, and a function that takes `&T` cannot change it. That a rule is free of I/O is checked by review, as in the base; a function that is not `async` and receives no pool, transaction or client cannot do I/O in this codebase, which makes the review easy.
6. **Transaction ownership.** The outer use case owns the transaction; lower functions receive `&mut PgConnection` and never begin or commit (ADR-0172).
7. **Assembly.** Only `app` knows every crate: it mounts routers, wires adapters, registers tasks and builds the OpenAPI document. The model registry of ADR-0003 (`db/models.py`) has no counterpart: SQLx has no model metadata, and migrations are SQL files.
8. **Cross-feature foreign keys** are declared in SQL migrations, which are outside the crates; code that needs data of another feature asks its platform crate or goes through `workflows`.

## One way to do common things (ADR-0047's table, in Rust)

| Task | The one way | Ban |
| --- | --- | --- |
| HTTP calls | The service's adapter and its shared `reqwest` client (ADR-0065) | Only adapter crates list `reqwest` in their manifest; the metadata test checks it |
| Identifiers | `core::ids::new_id()` (UUIDv7) and `new_random_id()` (UUIDv4) | Clippy `disallowed-methods`: `Uuid::new_v4`, `Uuid::now_v7` outside `core` |
| Current time | `core::clock::utc_now()`, called at the edge and passed down | Clippy `disallowed-methods`: the `now` functions of the standard library and of the date crate |
| Configuration | The typed settings object | Clippy `disallowed-methods`: `std::env::var` and `std::env::vars` |
| Logging | `tracing` macros, JSON output (ADR-0050) | Clippy `print_stdout`, `print_stderr`, `dbg_macro` |
| Blocking work | `tokio::task::spawn_blocking` | Clippy `disallowed-methods`: `std::thread::sleep`; `await_holding_lock` |
| TLS | rustls | cargo-deny `bans`: `openssl`, `native-tls` |

`clippy.toml` is read per crate folder, so `core` carries the one file that allows what the others ban.

**What is lost compared with the base, stated.** Python's features sit in one importable package and share models through a registry; here a type needed by two crates must be moved down to a platform crate or `core`. This is the orphan rule doing the job of ADR-0003's "a module is platform when business features need it", and it sometimes forces the move earlier than a Python developer would make it.

**Depends on:** ADR-0003, ADR-0047, ADR-0072, ADR-0073, ADR-0091, ADR-0116, ADR-0123, ADR-0125, ADR-0172, ADR-0176, ADR-0179, ADR-0181.

## Sources

- [The Cargo Book, workspaces (including `[workspace.dependencies]` and `[workspace.lints]`)](https://doc.rust-lang.org/cargo/reference/workspaces.html)
- [Clippy, lint configuration (`disallowed-methods`, `disallowed-types`)](https://doc.rust-lang.org/clippy/lint_configuration.html)
- [The Rust Reference, visibility and privacy](https://doc.rust-lang.org/reference/visibility-and-privacy.html)
- [cargo-modules (what it can check)](https://github.com/regexident/cargo-modules)
- [cargo-deny, bans](https://embarkstudios.github.io/cargo-deny/checks/bans/cfg.html)
- [matklad, Large Rust Workspaces](https://matklad.github.io/2021/08/22/large-rust-workspaces.html)

## Consolidation notes

Changed on 2026-12-14 to follow the rulings of `RECONCILIATION.md`, a file that is not in the repository.

- **R14:** `platform/operators` is the operator identity (own tables, sign-in, sessions), not "grants" on accounts; rule 1 says how it uses the `auth` crate, and names the operator commands as the coordinator aligned them.
- **R9:** the layout gains the Rust email templates (`templates/emails/`; the folder name is this record's choice).
- **R1, R5:** the layout shows `conformance-gaps.toml`; the binary builds two OpenAPI documents.
- **R20, R21:** ADR-0170 became ADR-0125 (and ADR-0123 for the folder layout); the crate `auth` inside the Rust workspace is confirmed by R21.
