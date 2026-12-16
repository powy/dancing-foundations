# feat(contract): add the schema snapshot, its generation and freshness check, and complete the naming convention

- **Task ID:** 2026-12-15-1635Z_none_contract-schema
- **Spec / slice:** docs/specs/CTR-backend-neutral-contract.md, slice CTR-S7
- **Ticket:** none
- **PR:** none yet · Stack: 32 of 66 on build/services-and-roles, base feat/contract-emails
- **Feature flag:** none

## Context
The database schema is now a committed contract file. `mise run generate:schema` migrates a throwaway copy of the test server's empty database with the reference backend, as the owner role, dumps it with the `pg_dump` of the server's own container (so the pinned PostgreSQL), and normalizes the dump in `scripts/src/repo_checks/schema_snapshot.py`: objects sorted, comments, owner statements and session settings removed, and the objects private to the backend left out. The result is `contract/schema.sql`. `contract/schema-exclusions/fastapi.txt` lists those private objects: Alembic's bookkeeping table and Procrastinate's tables, sequences, types, functions and indexes. `mise run check:schema` produces the snapshot twice, fails when the two differ, and fails when the committed file is stale; the `database` job of CI runs it, and a change to `contract/schema.sql`, the exclusion file or the generating code now starts that job. The generation refuses an exclusion entry that names nothing, and a snapshot that still holds an object of the bookkeeping or the job engine. The naming convention of constraints and indexes, already set in the metadata, now builds each name from the table and all the columns it covers, is written in `docs/conventions.md`, and is enforced by tests: a unit test of the metadata and of the rules on deliberate faults, and a database test on every constraint and index of the migrated database. This covers CTR-R16, CTR-R17 and CTR-R18.

## Decisions made during the work
- To confirm: the convention was widened from the first column only (`uq_<table>_<column_0>`) to all columns (`uq_<table>_<col1>_<col2>`), and indexes now use the table name and all columns (`ix_<table>_<columns>`). Why: composite uniqueness per organization (ADR-0044) would otherwise give two constraints of one table the same name. Alternative: keep the first column and name the composite ones by hand. No existing migration is affected (their names are written out and follow both forms); changing it later would be a rename migration. Logged in agent-log.
- To confirm: `pg_dump` runs inside the test server's container (`docker compose exec postgres-test pg_dump`), on a copy of `app_test` made with `CREATE DATABASE ... TEMPLATE`, so the version is the server's and no local PostgreSQL client is needed. Alternatives: a local `pg_dump` (version drift), or a script reading the catalogs (the fallback of ADR-0121 rule 1, kept for CTR-Q12). The copy is dropped whatever happens.
- To confirm: the freshness check is a task of its own, `check:schema`, run in the `database` job, not in `lint`: it needs Docker and the test database, which `lint` does not have. A change to the snapshot or its exclusions starts the `database` job (`ci_plan.py`).
- To confirm: the exclusion file allows `#` comment lines and blank lines, and must be sorted and free of duplicates. CTR-R18 only asks for names; the header comment states the rule where a reviewer reads it. An entry is valid when it is `alembic_version` or contains `procrastinate`.
- To confirm: the grant of `SELECT` on `alembic_version` to the application role (first migration) is left out of the snapshot, with the table: the bookkeeping is private to the backend.
- To confirm: the generated snapshot has no comment and no header, because the spec says comments are removed; `contract/README.md` says how it is made. Statements are sorted as text, so the file is not replayable in order; it is for reading and comparing.
- To confirm: the naming test leaves out not-null constraints (`contype n`, new in PostgreSQL 18) and constraint triggers: no name is chosen for them. A name over 63 characters is refused rather than cut.

## Findings
`mise` sets `APP_MIGRATION_DATABASE_URL` for every task it runs, pointing at the development database, and its shim keeps a value already set. A tool that migrates another database must set that variable itself (and `POSTGRES_PORT` and `POSTGRES_DB` for runs outside `mise run`); `schema_snapshot.py` does both.

## Open points
- CTR-Q12 (equal dumps from two tools) is proven with the second backend, in CTR-S13; the compare job is not built here.
- A table added by a later revision changes `schema.sql`: `mise run generate:schema` after each migration (written in `contract/README.md` and `AGENTS.md`).

## How to check
From a fresh checkout of the branch, with Docker: `mise run check:schema` (passes), then `mise run generate:schema` twice and `git diff --stat contract/schema.sql` (no change). To see the freshness check fail, add any revision under `backend/migrations/app/versions/` that creates a table and run `mise run check:schema`: it prints `changed: contract/schema.sql`. Then `mise run lint`, `mise run typecheck`, `mise run test:unit` and `mise run test`.

## Verification
`mise run lint` and `mise run typecheck` pass. `mise run test:unit`: backend 373 passed, scripts 729 passed (12 new tests in `test_schema_snapshot.py`, 3 in `test_ci_plan.py`). `mise run test`: 460 passed, including the 13 new naming tests (11 unit, 2 database) and the coverage check of the `CASE-` entries. `mise run check:schema` passes (about 8 s); with a table-creating revision added temporarily it failed with `changed: contract/schema.sql`, and passed again once removed. No arbiter or review round was run separately: the tests were written with the code they check.
