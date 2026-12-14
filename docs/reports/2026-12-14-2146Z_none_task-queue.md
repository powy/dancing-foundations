# feat(backend): add the task queue behind a small interface

- **Task ID:** 2026-12-14-2146Z_none_task-queue
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 18 of 24 on build/services-and-roles, base docs/closing-proofs
- **Feature flag:** none

## Context
Background work now has its engine and its interface, as ADR-0052 and ADR-0053 decide. Procrastinate 3.10.0 is behind `app.platform.tasks.api`: a task is declared with `TaskDefinition` (a name and the frozen Pydantic model of its arguments), and `enqueue(session, task, arguments)` writes the job on the driver connection of the caller's session, inside the business transaction, in a savepoint. It returns `Enqueued` or `AlreadyQueued` (a pending queueing key), raises on any other failure, and never commits. The queue's schema is Procrastinate's `schema.sql` for the pinned version, copied unchanged into `migrations/app/queue_sql/` and run by an Alembic revision that also grants the application role its rights. Autogeneration leaves the four queue tables out, and Squawk leaves the frozen revision out of scope. No worker, registered task or task context (organization, account, trace) exists yet.

## Decisions made during the work
- To confirm: `psycopg-pool` (LGPL-3.0, required by Procrastinate) gets a dated exception in `osv-scanner.toml` until 2027-03-12, like `psycopg`. ADR-0097 (proposed) names only `psycopg` and `psycopg-binary`: it should also name the pool. Alternative: widen the accepted licenses, or block the task.
- To confirm: the application role receives SELECT, INSERT, UPDATE and DELETE on the four queue tables and USAGE on three named sequences, since the API and the worker share it (ADR-0081). `EXECUTE` on the queue's functions relies on PostgreSQL's default for `PUBLIC`. Alternative: a worker role, or explicit function grants.
- To confirm: the revision declares `FROZEN_SQL`, which takes the whole revision out of Squawk's scope (`repo_checks.migration_lint.runs_frozen_sql`). Alternative: lint the revision except the frozen block.
- To confirm: the savepoint is psycopg's (`driver_connection.transaction()`), after the session has opened its transaction; the interface raises if none is open. SQLAlchemy's `begin_nested` left the connection in a failed transaction after a refused key, for a cause not found. Recorded in the agent-log.
- To confirm: the queueing key is stored as `<task name>:<key>`, because the library's unique index spans every task; `AlreadyQueued` returns the caller's key.
- To confirm: no spec exists for this item, so its tests carry no requirement ID.
- To confirm: the checks of the frozen files compare `schema.sql` with the installed library and the list in `library-scripts.txt` (39 scripts). Upgrading Procrastinate means following ADR-0053's order (a `pre` script in one release, a `post` script in a later one) and never editing the applied revision.

## What was tried
`session.begin_nested()` for the savepoint: a refused queueing key left the connection aborted. The first version of psycopg's savepoint also committed the job alone when `enqueue` was the session's first statement; both reviewers found it, and it is fixed and tested.

## Findings
psycopg's `transaction()` begins and commits its own transaction on an idle connection, and SQLAlchemy begins lazily, so a job could escape the business transaction. The acceptance tests now enqueue before any other statement.

## Open points
- `enqueue` carries no organization, account or trace context yet (ADR-0052); adding it changes the stored job format, so decide it with the first task.
- Task arguments are not checked for "identifiers only"; a `SecretStr` field would be stored masked.
- A failed enqueue raises Procrastinate's `ConnectorException`; no Import Linter contract yet keeps Procrastinate to `queue.py`.
- Procrastinate's functions keep PostgreSQL's default `EXECUTE` for `PUBLIC`.
- `scan:dependencies` still reports six vulnerabilities in two packages, as it did before this branch.

## How to check
From a fresh checkout, with Docker running:
- `mise run setup`, then `mise run test`: the queue's tests are `backend/tests/database/test_tasks.py` (rollback leaves no job, commit leaves one, another connection sees nothing before the commit, a real worker runs the job), the new tests of `test_migrations.py` (upgrade of an existing database, rights, check exclusion) and `backend/tests/test_task_queue_files.py`.
- `mise run lint`, `mise run typecheck`, `mise run test:unit`, `BASE=HEAD mise run lint:migrations`.

## Verification
- `mise run test`: 295 passed. `mise run test:unit`: passed. `mise run lint` and `mise run typecheck`: clean. `lint:migrations`: the frozen revision is reported out of scope.
- Red-test gate: the tests were written with the code, as the item is built without a plan; no arbiter verdict was asked.
- Review: a correctness and a risk review. Both found the commit-on-idle-connection defect, fixed with tests. Also fixed: the key scope, the task definition checks, the named sequences, the exclusion by exact table name. Left as open points or to confirm: function rights, the scope of the Squawk exemption, the frozen-file tests, the pool license, the arguments checks, the exception type.
