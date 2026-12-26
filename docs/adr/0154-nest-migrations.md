# ADR-0154: Nest.js migrations: plain SQL files with an up and a down part, run by dbmate

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Backend
- **Related:** spec decision NEST-D8. Narrowed by the consolidation to what is specific to Nest.js: who owns the schema with several backends, and how schemas are compared, is the shared record ADR-0121. The TypeScript counterpart of ADR-0011 (Alembic) and ADR-0075 (production migrations); it touches ADR-0080 (start-up check) and ADR-0081 (roles)

**What is decided.** Which tool writes and runs the Nest.js backend's migrations, and how that tool meets the shared rules of ADR-0121.

## What the shared record asks (ADR-0121)

A project picks one backend, so a Nest.js project has no Python: Alembic cannot be its migration runner. ADR-0121 decides the rest for every backend. In short:

1. **Each backend owns its migrations, with its own tool** (Alembic for FastAPI, dbmate here, SQLx for Rust). A project has one backend, so one tool. The alternative, one shared SQL history run by dbmate for every backend, is recorded in ADR-0121 as the option to take if the owner prefers one schema history over an untouched base.
2. **The contract schema is `contract/schema.sql`:** the output of `pg_dump --schema-only` on a pinned PostgreSQL version, from a database migrated by the reference backend, then normalized (sorted, comments and owner lines removed). CI migrates an empty database with this backend's series and roles, and compares; any difference fails. Tables, columns, types, defaults, constraints, indexes, functions and privileges are all in it.
3. **Private to this backend,** outside the comparison, listed in `contract/schema-exclusions/nest.txt`: pg-boss's objects (ADR-0157) and dbmate's two bookkeeping tables (rule 1 below). Nothing else.
4. **Constraint and index names** follow the one written naming convention, because they are compared.
5. **Stored values** use the formats of `contract/stored-formats.md` (spec, NEST-D44), so a database is readable by either backend.
6. **Changing backend on a database that has data** is possible for the contract schema, but is not a supported or tested feature; the queue's tables are never portable.

**Fallback for the snapshot.** If `pg_dump` output proves unstable between two databases built by different tools (to prove in the first slice), the comparison uses the catalog script this record first proposed: a small script of `scripts/` that reads PostgreSQL's catalogs (tables and columns by name, `pg_get_constraintdef`, `pg_get_indexdef`, `pg_get_functiondef`, the privileges of the application role) and writes reviewable text. A diff tool is not the fallback: migra is deprecated, Atlas keeps functions and triggers for its paid plan, Stripe's pg-schema-diff lists PostgreSQL 14 to 17 only.

## The Nest.js migration tool

| Option | Pros | Cons |
| --- | --- | --- |
| **Plain SQL files, each with its up and its down part, run by dbmate (chosen)** | Every rule of ADR-0075 can be followed: one transaction per migration by default, `transaction:false` on the migrations that hold a `CONCURRENTLY` operation, a real down part for each, timeouts written in the file; a separate bookkeeping table per series (`--migrations-table`), so the application's series and the authentication package's stay apart; the files are the SQL that Squawk lints, with nothing to render first; one small MIT binary, pinned by mise, released on 9 December 2026, also published as an npm package; no dependence on the data library, so ADR-0153 can change without touching history | Not generated from the table definitions: the author writes the SQL (in the foundation it mirrors the reference backend's revision); one binary added to the image for the release step |
| Drizzle Kit (`generate`, then Drizzle's migrator) | Generated from the table definitions, the workflow closest to Alembic's autogeneration; nothing to add | Forward-only: no down part, which rule 7 of ADR-0075 requires (a pull request adding it is still open); its folder layout changes in 1.0; per-migration control of the transaction could not be verified |
| node-pg-migrate 8 | Runs in Node, up and down, SQL or JavaScript files, a configurable bookkeeping table | Last release in December 2025; JavaScript migrations invite logic in migrations, which rule 6 forbids |
| Atlas | Declarative or versioned, strong linting | Default binaries under a commercial license; functions, triggers and row-level security are in the paid plan, and ADR-0081's purge functions are functions |

**Justification.** The base's migration rules are about SQL, transactions and reversibility; a tool that runs SQL files and nothing else follows them with the fewest surprises. Drizzle Kit fails on a rule the base states explicitly. Parity is kept here: the down part exists and CI runs up, down, up (rule 7).

**Rules.**

1. **Two series.** `backend-nest/migrations/` (table `app_schema_migrations`) and `packages/auth-nest/migrations/` (table `auth_schema_migrations`), found from the installed package, never by a repository path (ADR-0011). An application migration that needs an authentication table names the package migration it requires in a header comment, and `mise run migrate:nest` runs the package's series first; a test refuses an application migration that references a package table without that header.
2. **One file per revision**, named `<UTC timestamp>_<slug>.sql`, with `-- migrate:up` and `-- migrate:down`. In the foundation, each file carries in a comment the identifier of the Alembic revision it mirrors, so a reviewer compares them side by side; the schema comparison of ADR-0121 is the proof.
3. **ADR-0075 as written:** `lock_timeout` and `statement_timeout` at the top of each up part; one sensitive operation per file; `CONCURRENTLY` in its own file with `transaction:false`, starting with the `DROP … IF EXISTS` that makes it replayable; no data change; Squawk on the files; the job running `main`'s tests against the pull request's schema.
4. **Grants are explicit** in each file, for the application role whose name comes from configuration (ADR-0081). dbmate does not substitute variables in SQL, so the role's name reaches the file through a PostgreSQL setting the runner sets on its connection (`SET app.application_role = …`, read with `current_setting` inside a `DO` block). To confirm in the first slice; the fallback is a fixed role name per project, written once.
5. **The drift check, the counterpart of `alembic check`.** A test migrates a database with the SQL files, then asks Drizzle Kit to compare it with the table definitions of ADR-0153; any difference fails. The exact call is confirmed on the pinned version; the fallback is to introspect the database (`drizzle-kit pull`) and compare the result with the definitions.
6. **The start-up check of ADR-0080.** The API, the backoffice, the worker and the command line compare, for each series, the versions recorded in the database with the files shipped in the image: behind refuses to start, ahead starts with a warning, and the project identity row is checked as in the base. The identity table and its content are part of the contract schema.
7. **The queue's schema** is installed by a migration of the application's series from a frozen SQL file, as ADR-0053 does for Procrastinate, if pg-boss can export its schema as SQL for a pinned version; otherwise by pg-boss's own versioned installer run in the release step, with the start-up check reading pg-boss's schema version. Decided in the slice that builds the queue (ADR-0157).
8. **Drafting.** `mise run db:revision:nest <slug>` creates the empty file. A project that keeps only the Nest.js backend may draft the up part with `drizzle-kit generate` and paste it; the file stays the source.
9. **The exclusion list.** `contract/schema-exclusions/nest.txt` names `app_schema_migrations`, `auth_schema_migrations` and pg-boss's objects, and nothing else. A test fails when the migrated database holds an object that is neither in `contract/schema.sql` nor in this list.
10. **Which series owns what.** The tables of ADR-0072 are in the package's series, `sessions.client_name` of ADR-0107 included. The operator tables of ADR-0116 (`operators`, `operator_credentials`, `operator_factors`, `operator_sessions`, `operator_invitations`) and `runtime_settings` (ADR-0119) are application tables: they are in `backend-nest/migrations/`, and they are part of the contract schema.
11. **Names.** Constraints and indexes are named explicitly in the SQL, by the naming convention of ADR-0121; the constraint mapper of ADR-0153 relies on the same names.

**Discussion.**

- **The cost of writing migrations by hand.** For the foundation it is small: the reference revision exists and `alembic upgrade --sql` prints its SQL. For a derived Nest.js project it is a real difference from the FastAPI workflow, softened by rule 8. It is the price of keeping the down part and the per-migration transaction control.
- **dbmate in the image.** The release step (`migrate`) runs from the application's image (ADR-0100), so the binary is copied into it from dbmate's pinned image and scanned with the rest. A separate migration image was the alternative: one more artifact to version with the code.
- **If the owner prefers one shared SQL history** (the alternative recorded in ADR-0121). The Nest.js side is ready for it: its migrations are already plain SQL run by a neutral binary. The work would be on the base's side.

**Depends on:** ADR-0011, ADR-0031, ADR-0035, ADR-0053, ADR-0072, ADR-0075, ADR-0080, ADR-0081, ADR-0100, ADR-0107, ADR-0116, ADR-0119, ADR-0121, ADR-0153, ADR-0156, ADR-0157.

## Sources

- [dbmate (file format, `transaction:false`, `--migrations-table`, strict mode)](https://github.com/amacneil/dbmate) and [releases](https://github.com/amacneil/dbmate/releases)
- [Drizzle, migrations rollback discussion](https://github.com/drizzle-team/drizzle-orm/discussions/1339)
- [Drizzle, changes from 0.x to 1.0 (migration folders)](https://orm.drizzle.team/docs/v0-v1-changes)
- [node-pg-migrate](https://github.com/salsita/node-pg-migrate)
- [Atlas, pricing and feature tiers](https://atlasgo.io/pricing)
- [migra (deprecated)](https://github.com/djrobstep/migra)
- [pg-schema-diff](https://github.com/stripe/pg-schema-diff)
- [PostgreSQL, system information functions (`pg_get_constraintdef`, `pg_get_indexdef`, `pg_get_functiondef`)](https://www.postgresql.org/docs/current/functions-info.html)
- [Squawk](https://squawkhq.com/)

## Consolidation notes

- Retitled and narrowed to "Nest.js migrations" (R20). The first half ("who owns the schema": the options table, its justification, what "the same schema" means) moved to the shared record ADR-0121; a six-line summary of what that record asks replaces it. The file name still says `schema-ownership`; it should be renamed `0154-nest-migrations.md`.
- The snapshot is `contract/schema.sql`, a normalized `pg_dump`, not `contract/schema/snapshot.json`. The catalog script proposed here is kept as the fallback (R6).
- Private objects are listed in `contract/schema-exclusions/nest.txt` (R1, R6); rule 9 added.
- Changing backend on a database with data: possible for the contract schema, not a supported or tested feature (R7).
- Rule 10 added: operator tables and `runtime_settings` are application tables of the contract schema (R14); `sessions.client_name` is in the package's series (R17).
- Rule 11 added: explicit constraint and index names (R6).
- final check: the file is now named `0154-nest-migrations.md`; the rename asked in the first note is done, R43.
- The reference to ADR-0150 is replaced by ADR-0121 (R20).
- The tool choice (dbmate, SQL files with up and down parts) and rules 1 to 8 are unchanged.
