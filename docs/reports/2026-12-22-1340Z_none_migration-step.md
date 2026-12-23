# docs: document the connection budget and the separate migration step

- **Task ID:** 2026-12-22-1340Z_none_migration-step
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · base: main (stack: 1 of 1 on feat/migration-step)
- **Feature flag:** none

## Context
The separate migration step already exists on main: `alembic upgrade heads` runs as the owner role (the `migrate` task, `contract/commands.md`, the `migrate` service of the end-to-end stack), and the API and the worker refuse a database that is behind the code (ADR-0080). What was missing was the documented connection budget that ADR-0010 and ADR-0040 require. This branch adds `docs/connection-budget.md`, with the connections each process holds (API 15 by default, worker 6, migration step 1), the formula for the whole deployment including the overlap of old and new instances in a deployment, and the order of the migration step. A test keeps the document's default figures equal to the settings and fails when application code runs a migration.

## Decisions made during the work
- To confirm: the budget is a standalone `docs/connection-budget.md`, not a section of `docs/operations.md`, which does not exist yet (the operations-cli item will write it and can link to this file). Alternative: wait for that item.
- To confirm: the worker is counted as 6 connections: the queue library's default pool of 4, one listening connection (ADR-0211), and one for the application engine each task body opens for its run. The review found that ADR-0211's wording ("its jobs write through" the queue pool) does not match the code, where every task creates its own engine; the document states the real figure, and ADR-0211's consequence (which counted five) is corrected to six, a correction of a count that changes no decision (ADR-0005, point 4). The figure was read from the code, not measured on a running worker.
- To confirm: the reserve of 5 connections and the worked example (78 of PostgreSQL's default 100) are illustrative starting figures; each project replaces them with its hosting's.
- The "never migrates at start-up" rule is checked by a source-text test (no `alembic.command` or `upgrade(` in `backend/src/app`), the cheapest guard; the refusal of a database that is behind was already tested in `tests/database/test_startup.py` and `test_worker.py`.

## How to check
- `cd backend && uv run --locked pytest tests/test_connection_budget.py`
- Read `docs/connection-budget.md` against `APP_DATABASE_POOL_SIZE` and `APP_DATABASE_MAX_OVERFLOW` in `contract/settings.md`.

## Verification
The full project check (`ci-check.sh`) was run on the branch; see the outcome of the task. The new tests pass: the default figures, the worked example's sum, the migration pattern against known upgrade calls, and the scan of `backend/src/app`. The review ran the correctness and design reviewers on the commit; the correctness review's blocking finding (the worker's figure) and its minor ones (reserved connections, cited ADRs, test reading the environment) were fixed. Not taken: a stricter migration guard (an Import Linter contract, a scan of the Dockerfile); the source-text test is a stated heuristic.
