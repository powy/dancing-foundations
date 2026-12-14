# ADR-0031: Test database isolation: one database per test, hybrid if the measured cost requires it

- **Status:** Accepted
- **Date:** 2026-12-05 (converted from the earlier register; its history is in the [changelog](changelog.md))
- **Topic:** Testing

The first draft required one database per test before any alternative was compared, so that requirement is not used as a criterion here. The comparison below reaches the same choice for a different reason: correctness and simplicity come first, and speed is a measured trigger for change.

| Option | Pros | Cons |
| --- | --- | --- |
| **One database per test (chosen).** Cloned from the worker's template, dropped after the test | Real COMMIT everywhere; full isolation; a single mechanism; no risk of using the wrong fixture | Clone cost on every test (to be measured; it depends on template size and Postgres configuration); the clone path must be hardened against open connections |
| **Hybrid (fallback).** One database per xdist worker; each test rolled back by default (`create_savepoint`); `fresh_db` clones a new database on demand | Fast default; full isolation where it matters; the tests that need it are explicit | Two mechanisms to understand; a test that needs real commits can pass for the wrong reason under rollback unless that is detected automatically |
| Transaction rollback only | Fastest; simplest; widely documented | No real COMMIT; misses code with its own connections, concurrency, deferred constraints, NOTIFY and end-to-end tests |
| One shared database per worker, truncated between tests | Real commits; simple | Fixed cost per test that grows with the number of tables; truncation order and foreign keys to manage |

**Justification.**

- A savepoint release is not a COMMIT. Code whose correctness depends on transaction boundaries (the email outbox of ADR-0041, background tasks, locks) needs real commits.
- The clone fixture is required in every option (it is `fresh_db` in the hybrid), so building it first costs nothing extra. The rollback layer is an optimization, added only if measurements justify it.
- Speed matters because tests run constantly, including by agents after each change. For a targeted run (a single file), the fixed session cost of building the template dominates, and the template cache addresses it.

**Discussion.**

- **Clone mechanics.** `CREATE DATABASE ... TEMPLATE` copies the files without replaying migrations; its cost scales with the template's size.
  - PostgreSQL refuses the clone if anything is connected to the source.
  - The clone locks the source, so two workers cannot clone the same template at once. Clones are chained instead: migrated template, then one template per worker, then per-test clones.
- **Hardening the clone path (mandatory).**
  - Before each clone, other sessions are evicted from the template with `pg_terminate_backend` on every `pg_stat_activity` row for that database except the current one. Clone and drop go through the same helper (with `DROP DATABASE ... WITH (FORCE)`), so the two paths cannot drift apart.
  - Disposing the pool is not enough: it only closes that pool's connections, and a canceled query (for example a `statement_timeout` cancellation) can strand a connection elsewhere. The tests that play with connection lifetimes are exactly the ones that leak.
  - Fail fast: no retry loop on a failed clone; the test fails immediately with the PostgreSQL error.
  - A regression test holds a session open on a template and asserts that the clone still succeeds.
- **Speed.**
  - The test server runs with `fsync=off`, `synchronous_commit=off` and `full_page_writes=off`, optionally on tmpfs (ADR-0032). Both clone strategies are measured: `STRATEGY = WAL_LOG` (the default since PostgreSQL 15) and `FILE_COPY`.
  - The migrated template is cached between local runs, keyed on a hash of the migrations (the equivalent of pytest-django's `--reuse-db`). CI always rebuilds it from scratch, so migrations stay tested.
- **Preparing the transition at no cost.**
  - Tests use a single `db_session` fixture and never depend directly on "a new database"; switching to the hybrid then changes only that fixture's implementation.
  - Tests that need real commits are marked now (`real_commit`), even though every test already gets them. Fixtures for features that spawn background work or use the outbox require the marker themselves.
  - Tests never assume specific generated IDs or sequence values (sequences advance even after a rollback); they do check that the API returns the ID of the right resource.
- **If the hybrid is adopted.**
  - Rollback uses `join_transaction_mode="create_savepoint"`, with FastAPI's session dependency overridden to yield the test session. The same pattern works with `AsyncSession` (ADR-0009); pytest-asyncio's loop scope must match the session-scoped connection.
  - Blind spots of rollback: code with its own connection or session (outbox worker, background tasks); concurrency between transactions; deferred constraints (checked only at commit); `LISTEN`/`NOTIFY` (delivered only at commit); `SET TRANSACTION ISOLATION LEVEL`; transaction-scoped advisory locks; code that manages its own `begin()`; a real server for end-to-end tests (ADR-0034).
  - `fresh_db` clones from the template, never from the worker database, which rollback tests keep open.
  - **Condition for validating the hybrid:** in rollback mode, a hook on the application engine (`checkout` or `connect` events) raises if code opens any connection other than the test's. A wrong-fixture false pass then becomes an explicit failure; AGENTS.md (ADR-0004) and review are secondary safeguards.
- **Parallelism.** Each xdist worker owns its template, so workers never share data. A durations cache gives a stable split; without one, test order changes from run to run and makes connection races intermittent.
- **Observability.** CI logs clone time per test and publishes the PostgreSQL logs as an artifact: clone errors appear in the PostgreSQL container's stderr, not in pytest's output.
- **Measurements.** Clone time per test with the tuned configuration, for both strategies; latency of a targeted run (one file); total suite time, locally and in CI; share of tests marked `real_commit`.
- **Baseline (2026-12-12, one table, one revision; to repeat when the schema has grown).** Clone of a migrated template, median of 40 on the test server: `WAL_LOG` 41 ms, `FILE_COPY` 30 ms (`tests/measure_clones.py`). Whole backend suite in one process: 38.9 s, of which 1.1 s for the 16 clones of the run, 3 %. A run of one test file: 3.5 s from the command to its end. The default stays `WAL_LOG`, as the record says; nothing is near the thresholds below.
- **Decision criteria.**
  - Switch to the hybrid if clone overhead exceeds **40%** of total suite time, or if the run of a single test file exceeds **10 seconds**. Both thresholds are fixed here, before the first measurement, so that the measurement cannot influence them.
  - The hybrid is validated only with automatic second-connection detection.
  - If `real_commit` tests become the majority, the switch is never worth it and one database per test stays.

**Depends on:** ADR-0004, ADR-0007, ADR-0009, ADR-0011, ADR-0030, ADR-0032, ADR-0034, ADR-0041.

## Sources

- [SQLAlchemy: joining a session into an external transaction (create\_savepoint)](https://docs.sqlalchemy.org/en/21/orm/session_transaction.html)
