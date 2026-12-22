# docs: document the connection budget and the separate migration step

- **Task ID:** 2026-12-22-1340Z_none_migration-step
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · base: main (stack: 1 of 1 on feat/migration-step)
- **Feature flag:** none

## Context
The separate migration step already exists on main: `alembic upgrade heads` runs as the owner role (the `migrate` task, `contract/commands.md`, the `migrate` service of the end-to-end stack), and the API and the worker refuse a database that is behind the code (ADR-0080). What was missing was the documented connection budget that ADR-0010 and ADR-0040 require. This branch adds `docs/connection-budget.md`, with the connections each process holds (API 15 by default, worker 5, migration step 1), the formula for the whole deployment including the overlap of old and new instances in a deployment, and the order of the migration step. A test keeps the document's default figures equal to the settings and fails when application code runs a migration.

## Decisions made during the work
- To confirm: the budget is a standalone `docs/connection-budget.md`, not a section of `docs/operations.md`, which does not exist yet (the operations-cli item will write it and can link to this file). Alternative: wait for that item.
- To confirm: the worker is counted as 5 connections (the queue library's default pool of 4 plus one listening connection, as ADR-0211 states), and its start-up engine is counted as zero at rest since it is disposed before the first job. This was read from the code, not measured on a running worker.
- To confirm: the reserve of 5 connections and the worked example (76 of PostgreSQL's default 100) are illustrative starting figures; each project replaces them with its hosting's.
- The "never migrates at start-up" rule is checked by a source-text test (no `alembic.command` or `upgrade(` in `backend/src/app`), the cheapest guard; the refusal of a database that is behind was already tested in `tests/database/test_startup.py` and `test_worker.py`.

## How to check
- `cd backend && uv run --locked pytest tests/test_connection_budget.py`
- Read `docs/connection-budget.md` against `APP_DATABASE_POOL_SIZE` and `APP_DATABASE_MAX_OVERFLOW` in `contract/settings.md`.
- The shutdown proof on the final image is `mise run test:image` (needs Docker).

## Verification
The full project check (`ci-check.sh`) was run on the branch; see the outcome of the task. The two new tests pass. The review ran the correctness and design reviewers on the commit; their findings were handled before this record.
