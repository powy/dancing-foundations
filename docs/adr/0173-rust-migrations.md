# ADR-0173: Rust migrations: SQLx's migration runner, two series, an `app migrate` command

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Backend
- **Related:** spec decision RUST-D4. The Rust counterpart of ADR-0011 (Alembic), ADR-0075 (production migrations), ADR-0080 point 1 (schema check at start-up) and ADR-0081 (roles). Who owns the schema with several backends, and how schemas are compared, is the shared record ADR-0121; the Nest.js counterpart of this record is ADR-0154

**What is decided.** Which tool runs migrations in the Rust backend, with the rules of ADR-0075 restated for it, and how the Rust backend meets ADR-0121.

## What ADR-0121 decides, and how the Rust backend meets it

ADR-0121 is the authority; this is a reminder, not a second decision.

- **Each backend owns its migrations with its own tool** (Alembic; dbmate for Nest.js; SQLx here). A project keeps one backend, so one tool. The alternative, one shared SQL history run by dbmate for every backend, is recorded in ADR-0121 as the option to take if the owner prefers one schema history (spec question RUST-Q4).
- **The contract schema is the committed file `contract/schema.sql`**, produced by `pg_dump --schema-only` on a pinned PostgreSQL version from a database migrated by the reference backend, then normalized (sorted, comments and owner lines removed). If `pg_dump` output proves unstable, the fallback is a snapshot script that reads the catalogs; the file stays reviewable text either way.

What the Rust backend does:

1. **The comparison job.** CI migrates an empty database with `app migrate`, as the owner role, with the same role names as the reference, dumps it the same way, and compares the result with `contract/schema.sql`: tables, columns in order, types, defaults, constraints with their names, indexes, functions, and the rights of each role. A schema diff tool gives a readable report when it fails (candidate: Stripe's pg-schema-diff 1.0.10, MIT; the free edition of Atlas does not compare functions or sequences, and migra is deprecated).
2. **The proof that `pg_dump` output is stable enough** to compare two builds of the same schema is done in the first Rust slice (S0b), if the Nest.js backend has not already done it.
3. **Private objects,** excluded from the comparison and listed by name in `contract/schema-exclusions/rust.txt`: SQLx's two bookkeeping tables and the job engine's tables and functions (ADR-0177). Nothing else. Everything else must be equal, constraint and index names included: they follow the naming convention of ADR-0121, and error translation relies on constraint names (ADR-0179).
4. **The operator tables** (`operators`, `operator_credentials`, `operator_factors`, `operator_sessions`, `operator_invitations`, ADR-0116) and `runtime_settings` (ADR-0119) are part of the contract schema. In Rust they belong to the application's series, not to the authentication crate's.
5. The rights test of ADR-0081 (declared rights equal real rights, both directions) and the foreign-key inspection of the log tables read the database, which the conformance suite never does, so they are `CASE-` cases with a Rust test, as in every backend (ADR-0121, ADR-0124).
6. A declared gap (ADR-0125, `backend-rust/conformance-gaps.toml`) names the tables the Rust backend does not have yet.
7. **Stored data.** The stored formats of durable values are those of `contract/stored-formats.md`. Changing backend on a database that has data is possible for the contract schema, but it is not a supported or tested feature; the job engine's tables are never portable (ADR-0121).

## Migrations in Rust

| Option | Pros | Cons |
| --- | --- | --- |
| **SQLx's migration runner: plain SQL files, embedded in the binary (chosen)** | Already in the chosen library (ADR-0172); SQL files are what Squawk reads and what the compile-time query check runs against; reversible pairs; each file in its own transaction, with an opt-out for `CONCURRENTLY`; a checksum refuses an edited migration | No autogeneration: every migration is written by hand; no branches or dependencies between series; no code migrations |
| refinery (0.10.0) | SQL or Rust migrations; several drivers | A second library for what SQLx already does; no down migrations |
| SeaORM's migrator (2.0.4) | Migrations written in Rust with a schema builder | Tied to SeaORM, not chosen; generated SQL is harder to compare with the reference's |
| A language-neutral tool (dbmate 2.39.0, Atlas, Flyway) | Independent of the backend | A second tool beside SQLx's, whose `query!` check wants the same files anyway |

**Rules (ADR-0011 and ADR-0075 restated).**

1. **Written by hand, from the reference.** In the foundation, a Rust migration is written from the SQL the matching Alembic revision produces (`alembic upgrade --sql`, bookkeeping statements removed), then reviewed; the comparison with `contract/schema.sql` proves the result. In a derived project it is simply written, and the project regenerates `contract/schema.sql` from its own backend.
2. **Two series, two bookkeeping tables.** The application's migrations live in `backend-rust/migrations/`, the authentication crate's inside the crate (ADR-0176). Each series has its own bookkeeping table, which SQLx 0.9 allows through its configuration file; that this setting also governs the migrator embedded in the binary is confirmed in the first slice, and the fallback is one table with a reserved range of version numbers per series. `app migrate` applies the authentication series first, then the application's. There is no `depends_on`: an application migration may rely on the authentication schema of the crate version in `Cargo.lock`, which is fixed.
3. **`app migrate` is a command, never a side effect of starting.** It runs as the owner role, as a serialized release step from the same image (ADR-0075 rule 8), and is retried a limited number of times by the deployment.
4. **Rights are granted by each migration, to a role whose name comes from configuration** (ADR-0081). SQL files cannot read configuration, so `app migrate` sets a session variable (`app.application_role`) before running, and migrations grant through `format('%I', current_setting('app.application_role'))` in a `DO` block. No helper function is left in the schema, so the comparison stays clean.
5. **Timeouts in every file:** `SET LOCAL lock_timeout` and `statement_timeout` at the top; one sensitive operation per file.
6. **`CONCURRENTLY` in its own file,** whose first line is `-- no-transaction` (it must be the very first bytes), starting with `DROP INDEX CONCURRENTLY IF EXISTS` so a rerun is clean.
7. **Reversible.** Every migration is an `up` and a `down` file; CI upgrades, reverts and upgrades again. Production does not revert by default.
8. **Data outside migrations;** destructive changes one release after the code stops using them; the constraint recipes and the expand-and-contract table of ADR-0075 apply as written. The renaming rule becomes: keep the column's name in SQL and rename the Rust field (`#[sqlx(rename = "title")]` or an alias in the query).
9. **CI:** Squawk (2.75.0) on the new `.sql` files directly; `main`'s tests against the pull request's schema; migrations tested with old data in the cases ADR-0075 lists.
10. **A published authentication migration is never edited;** SQLx's checksum enforces it for every migration.

**The schema check at start-up (ADR-0080 point 1).** The binary embeds the list of its migrations. At start, `serve`, `worker` and `backoffice` read both bookkeeping tables and the project identity table: another project's database or no identity refuses to start; a migration the binary knows and the database lacks refuses to start; a migration the database has and the binary does not know starts with a warning that names it. The strictest result of the two series applies. SQLx's own check treats an unknown applied migration as an error by default, so this comparison is our own code, a few lines.

**Depends on:** ADR-0011, ADR-0053, ADR-0072, ADR-0075, ADR-0080, ADR-0081, ADR-0116, ADR-0119, ADR-0121, ADR-0124, ADR-0125, ADR-0172, ADR-0176, ADR-0177.

## Sources

- [SQLx, `migrate!`](https://docs.rs/sqlx/latest/sqlx/macro.migrate.html), [migration source (`-- no-transaction`)](https://raw.githubusercontent.com/transact-rs/sqlx/main/sqlx-core/src/migrate/migration.rs), [command-line tool](https://raw.githubusercontent.com/transact-rs/sqlx/main/sqlx-cli/README.md)
- [Alembic, offline mode (`--sql`) and its limits](https://alembic.sqlalchemy.org/en/latest/offline.html)
- [pg-schema-diff (Stripe)](https://github.com/stripe/pg-schema-diff), [Atlas community edition limits](https://atlasgo.io/community-edition), [migra (deprecated)](https://github.com/djrobstep/migra)
- [dbmate](https://github.com/amacneil/dbmate), [refinery](https://crates.io/crates/refinery)
- [Squawk](https://squawkhq.com/docs/) (2.75.0)
- [PostgreSQL, `pg_dump`](https://www.postgresql.org/docs/current/app-pgdump.html)

## Consolidation notes

Changed on 2026-12-14 to follow the rulings of `RECONCILIATION.md`, a file that is not in the repository.

- **R20:** narrowed to "Rust migrations" and retitled. The shared half ("who owns the schema": the four options, the justification, what it asks of the base) moved to ADR-0121; a short reminder and the Rust side of the comparison stay here. The file was renamed from `0173-schema-ownership-and-rust-migrations.md`.
- **R20:** ADR-0170 became ADR-0125 and ADR-0175 became ADR-0124.
- **R6:** the comparison is against the committed `contract/schema.sql` (from `pg_dump`, normalized; catalog script as the fallback), not against a second database migrated by Alembic in the same job.
- **R1:** private objects are listed in `contract/schema-exclusions/rust.txt`, not in `docs/backends.md`.
- **R7:** stored formats are shared; changing backend on live data is possible but not a supported feature.
- **R14:** the operator tables and `runtime_settings` are in the contract schema, in the application's migration series.
- final check: the rights test and the log foreign-key inspection are `CASE-` tests of this backend, not in the conformance suite, R44.
