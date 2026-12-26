# ADR-0172: Rust data access: SQLx, with queries checked at compile time and an explicit unit-of-work block

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Backend
- **Related:** spec decision RUST-D3. The Rust counterpart of ADR-0008 (SQLAlchemy), ADR-0009 (async, unit of work), ADR-0010 (driver) and ADR-0084 (identifiers)

**What is decided.** How the Rust backend talks to PostgreSQL: the library, how transactions open and commit, and how a job is enqueued in the business transaction. The schema itself is given: it is the contract schema `contract/schema.sql` (ADR-0121), so the library is chosen to *use* a given schema well, not to design one.

Versions and download counts read on crates.io on 2026-12-14 (downloads: last 90 days).

| Option | Version | Downloads | Pros | Cons |
| --- | --- | --- | --- | --- |
| **SQLx (chosen)** | 0.9.1 (2026-11-18) | 71 million | Plain SQL, and the `query!` macros check each statement against the real schema at compile time: a renamed column or a wrong type fails the build; async from the start; includes the pool, the driver, a migration runner and a command-line tool, so one dependency covers ADR-0008, ADR-0010 and ADR-0011; the most used; the job engines considered in ADR-0177 accept its transactions | Not an ORM: no generated `INSERT`, no relations; still 0.x (0.9 in May 2026 had breaking changes; the repository moved to the `transact-rs` organization); the checked macros need a database or committed metadata at build time; nullability is inferred and sometimes wrong (outer joins), fixed by an annotation in the query |
| Diesel with diesel-async | 2.4.1 / 0.10.1 (2026-12-04) | 15 million / 8 million | The most mature Rust ORM, stable 2.x; queries built in Rust and fully type-checked without a database at build time | Its typed query language is a second language to learn, with long compile errors; async is an add-on crate; the schema is described a second time in `schema.rs`; the job engines do not share its connections, so the atomic enqueue of ADR-0052 would need the outbox |
| SeaORM | 2.0.4 (2026-09-27) | 7 million | An ORM in the Active Record style, async, built on SQLx; closest to what a SQLAlchemy or Django developer expects; entities generated from the database | Queries are checked at run time, not at build time; a dynamic layer over a schema that is already fixed elsewhere; smaller user base |
| tokio-postgres with generated code (Cornucopia 1.0.1) | 0.7.19 | 35 million / 0.1 million | SQL files turned into typed Rust functions; no macro needing a database | Cornucopia is small (and absorbed its fork Clorinde in 2026); pool and migrations to assemble; the job engines are built on SQLx |

**Justification.**

- **The schema is given.** The tables, constraints and roles are the contract's, proven equal by a comparison with `contract/schema.sql` (ADR-0121, ADR-0173). An ORM's main gift, deriving the schema from models, is of no use; what matters is that every statement is checked against that schema. SQLx's macros do exactly that, and they turn "the Rust code still matches the shared schema" into a build error.
- **The same style as the reference.** ADR-0008 chose SQLAlchemy for "explicit control", with models separate from API schemas. SQL in the code, row structs private to each crate and separate response types is the same separation (ADR-0178).
- **Employability and dynamism.** SQLx is the most downloaded of the three and the usual companion of Axum. Diesel is the answer for a team that wants no SQL strings; it is a sound choice and loses here on the queue integration and on async being secondary.
- **Honest cost.** A simple CRUD feature is more lines than with SQLAlchemy: each statement is written out. A dynamic query (optional filters) uses `QueryBuilder`, which is not checked at build time, so ADR-0061's allow-list matters twice: each allowed ordering is one static, checked query.

## Rules

1. **Checked macros by default.** `query!`, `query_as!` and `query_scalar!` for every static statement. The unchecked `query()` and `QueryBuilder` are allowed only in the modules that build dynamic lists, and each such statement has an integration test.
2. **Offline metadata is committed.** `cargo sqlx prepare --workspace` writes `.sqlx/`; builds in CI and in the image set `SQLX_OFFLINE=true` and need no database; `cargo sqlx prepare --check` fails CI when the metadata is stale. It is the counterpart of `alembic check`: code and schema cannot drift apart unseen.
3. **Rows are private.** A struct that maps a row never leaves its crate; public functions return plain types (ADR-0178). Nullability overrides (`"col!"`, `"col?"`) are written only with a comment saying why the inference is wrong.
4. **The pool has explicit settings:** maximum connections, acquire timeout, idle and maximum lifetime, from the same configuration names as the reference's pool (`contract/settings.md`, ADR-0123). Every new connection sets its time zone to UTC and the statement and idle-in-transaction timeouts (ADR-0063, ADR-0053).
5. **Behind a connection pooler.** SQLx uses prepared statements, which transaction-mode poolers handle only in recent versions. It is the same open point as ADR-0010's ("whether production uses a pooler"), checked at the first deployment; the statement cache can be turned off by configuration.

## The unit-of-work block (ADR-0009)

The reference's choice and its reasons apply unchanged; Rust makes two of its rules structural.

```rust
let outcome = unit_of_work(&state.db, &actor, |tx| async move {
    items::service::create_item(tx, &context, input, now).await
}).await?;            // committed here, before the response is built
```

- **No connection outside a block.** Handlers and services never receive the pool. They receive `&mut PgConnection` from the block, which is the only way to run a statement.
- **A function that receives `&mut PgConnection` cannot commit.** Only the block owns the transaction object. "Lower-level functions never commit" (ADR-0003) and "the package never commits" (ADR-0072) are conventions in Python and types here.
- **Commit before the response,** by construction: the block returns after the commit, and a failed commit is a `Failure` (ADR-0179). A transaction dropped without commit rolls back.
- **The check at the edge and the check at the operation** are the reference's: the extractors that authenticate and resolve the organization run their own short block; opening a block for a signed-in actor re-reads the session and the membership `FOR SHARE` in the same transaction (ADR-0009, ADR-0054).
- **A borrow cannot be held across an external call by accident,** but a block can still contain one. The rule "no external I/O inside a block" is proven as in the reference: the block opens a transaction span, and the trace test asserts no such span is open during a simulated external call (ADR-0050).
- **Savepoints** (`tx.begin()` on the connection) are used where the reference uses them: the "already queued" refusal of ADR-0053.
- The four proofs of ADR-0009 are named cases (`CASE-…` of `contract/behavior-cases.md`, ADR-0124) and exist in the Rust tests.

## Enqueue in the business transaction (ADR-0052)

`tasks::enqueue(tx, task, arguments)` takes the block's connection, as the reference's takes the session. There is no overload without it, so enqueueing after the commit does not compile. The adapter never commits; a failed enqueue fails the block. Which engine is behind it is ADR-0177.

## Values

| Value | Rust type | Rule |
| --- | --- | --- |
| Identifier | `uuid::Uuid` (crate 1.29.3, feature `v7`) | One helper in `core` calls `Uuid::now_v7()`, which is ordered within a process; UUIDv4 through the same helper where a time must not be encoded (ADR-0084). Generated in the application, as the reference; PostgreSQL's native `uuidv7()` is not used |
| Instant | `chrono::DateTime<Utc>` (chrono 0.4.46) | `timestamptz`; one serializer writes RFC 3339 UTC with `Z` and six digits, always six; input without an offset is refused (ADR-0063). `chrono` keeps nanoseconds and PostgreSQL microseconds, so nothing is lost; a value made in Rust is truncated to microseconds before it is compared or used in a cursor or an `ETag`. `chrono` over `time` (0.3.55) for its wider use; `jiff` (1.1.1) has no native SQLx support yet |
| Date | `chrono::NaiveDate` | `YYYY-MM-DD` |
| Decimal, money | `rust_decimal::Decimal` (1.43.0) | `numeric`; a string on the wire, never a float |
| Large integer | `i64` | A string on the wire through one serde helper |
| JSONB document | A typed struct through `sqlx::types::Json<T>` | Parsed at the boundary like any input (ADR-0047, ADR-0016); the stored shape is the one of `contract/stored-formats.md` |
| Opaque values (cursor content, `ETag`, idempotency fingerprint) | Private types of `core` | Built by this backend as it likes; clients never read them, and they are not compared with the reference's |

**What would change this decision.** SQLx stalling after its move, or a project whose domain is rich in relations and aggregates, for which Diesel or SeaORM would write less code. Services hide the queries, so the change is contained in each crate's `queries.rs`, but it is a rewrite of every query.

**Depends on:** ADR-0003, ADR-0008, ADR-0009, ADR-0010, ADR-0050, ADR-0052, ADR-0061, ADR-0063, ADR-0072, ADR-0084, ADR-0121, ADR-0123, ADR-0124, ADR-0173, ADR-0177, ADR-0178, ADR-0179.

## Sources

- [SQLx](https://crates.io/crates/sqlx) (0.9.1), [changelog](https://raw.githubusercontent.com/transact-rs/sqlx/main/CHANGELOG.md), [`query!`](https://docs.rs/sqlx/latest/sqlx/macro.query.html), [command-line tool and offline mode](https://raw.githubusercontent.com/transact-rs/sqlx/main/sqlx-cli/README.md)
- [Diesel](https://diesel.rs/) (2.4.1) and [diesel-async](https://crates.io/crates/diesel-async)
- [SeaORM](https://www.sea-ql.org/SeaORM/) (2.0.4)
- [Cornucopia](https://github.com/cornucopia-rs/cornucopia) and [tokio-postgres](https://crates.io/crates/tokio-postgres)
- [uuid, `Uuid::now_v7`](https://docs.rs/uuid/latest/uuid/struct.Uuid.html)
- [chrono](https://crates.io/crates/chrono), [time](https://crates.io/crates/time), [jiff-sqlx](https://docs.rs/jiff-sqlx/latest/jiff_sqlx/), [rust_decimal](https://crates.io/crates/rust_decimal)
- [PostgreSQL, versioning policy (19.0 released 2026-11-19)](https://www.postgresql.org/support/versioning/)

## Consolidation notes

Changed on 2026-12-14 to follow the rulings of `RECONCILIATION.md`, a file that is not in the repository.

- **R20:** ADR-0170 became ADR-0123 (configuration names) and ADR-0175 became ADR-0124; "who owns the schema" is cited as ADR-0121, ADR-0173 keeps the Rust migrations.
- **R6, R1:** the given schema is `contract/schema.sql`; setting names are those of `contract/settings.md`.
- **R4:** named cases are `CASE-` identifiers.
- **R24:** six fractional digits stated as "always six", with the truncation to microseconds; a row added for opaque values, private to this backend.
- **R7:** JSONB shapes follow `contract/stored-formats.md`.
