# feat(backend): refuse to start on a database that is behind or not this project's, and add /readyz

- **Task ID:** 2026-12-12-1424Z_none_startup-checks
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 6 of 17 on build/services-and-roles, base ci/migration-checks
- **Feature flag:** none

## Context
The API now checks its database before it takes traffic, as ADR-0080 decides. When the application starts (never at import), its lifespan reads the revisions recorded in `alembic_version` and the name in the one-row `project_identity` table, and compares them with the revisions of the code. A database with no identity row, with another project's name, or behind the code in any series refuses the start with a message saying what to do; a database ahead of the code starts and logs a warning that names the unknown revision. The comparison is a pure function over a list of series, each with its revisions and head, which applies the strictest result, so a worker and a second series reuse it unchanged. `/readyz` answers 200 when the database answers a `SELECT 1` within 1.5 seconds and the process is not shutting down, and 503 otherwise, with no detail; `/healthz` checks nothing external and stays up. The first migration now also grants the application role read access to `alembic_version`, which the check needs.

## Decisions made during the work
- To confirm: the read grant on `alembic_version` is added to the existing first revision rather than a second one. Nothing is deployed, and the migration tests assume a single head. Alternative: a second revision, which keeps the first one untouched once it is released. Cost: a development database migrated before this change must be downgraded to base and migrated again (the start-up check then names the missing right as a permission error). Logged in the agent log.
- To confirm: an unknown revision in the database is attributed to a series that has no revision of its own recorded; a series with a known earlier revision is behind, and behind beats ahead. With two series, one at its head and one at an unknown revision, only the second is ahead. Alternative: tag each revision with its series in the table, which Alembic does not do. Logged.
- To confirm: the identity check comes before the schema check, so another project's database that looks ahead of the code is refused, not started with a warning (ADR-0080).
- To confirm: the project's name is the constant `PROJECT_NAME` in `app.core.startup`, equal to the one in the first migration, and a test keeps them equal. Alternative: a setting, which would let a deployment name the project differently from its database. A derived project changes both.
- To confirm: the lifespan always runs the checks, so an application with no database URL refuses to start in every environment. Tests that need no database use a client that does not run the lifespan. Alternative: skip the checks in the test environment, which would leave a path where the checks silently do not run.
- To confirm: the readiness timeout is a setting, `APP_READINESS_TIMEOUT_SECONDS`, default 1.5 seconds (ADR-0080 says one to two). `/readyz` reports `not_ready` with no reason; the reason would publish the state of the infrastructure.
- To confirm: the `ShutdownFlag` is created and read by `/readyz` now; nothing sets it yet. The ordered shutdown sets it.
- To confirm: `load_code_series` finds `alembic.ini` relative to the source tree (`backend/alembic.ini`). A production image that copies the package without `backend/alembic.ini` and `migrations/` needs to ship them or pass another path; the image is built in a later change.

## Findings
- The application role owns nothing and had no right on `alembic_version`, so the first run of the check against a migrated development database failed with a permission error; the tests with a database found the same through the application role.
- A table that does not exist is read as nothing recorded (through `to_regclass`), so a database never migrated is refused with the message about the missing identity, not a SQL error.

## Open points
- The comparison is tested with two series on plain values only; two real series arrive with the authentication package.
- When there are more series with nothing recorded than unknown revisions, the comparison cannot tell which series was never applied, so it reads all of them as behind and refuses: the cautious reading.
- The read of the database at start is bounded at 30 seconds, then refuses; the migration files are read in a thread. A failed readiness probe logs the exception class only.
- The same checks in the worker come with the worker.

## How to check
From a fresh checkout of the branch, with the tools installed (`mise install`) and the services up:
- `mise run lint`, `mise run typecheck`, `mise run test:unit`, then `mise run test`.
- `mise run migrate`, then `mise run dev:api`: `curl localhost:8000/healthz` and `curl localhost:8000/readyz` answer 200. Stop the `postgres` service: `/healthz` stays 200 and `/readyz` answers 503 with `{"status":"not_ready"}`; start it again and `/readyz` returns to 200.
- Faults: in `tests/database/test_startup.py`, a database whose `alembic_version` was emptied, one never migrated, one with no identity row and one named `other-project` each refuse the start. Disable the identity comparison in `decide_start` and the other project's test fails.

## Verification
- `mise run lint`: passes. `mise run typecheck`: no issues in 34 and 36 files.
- `mise run test:unit`: 471 passed in `scripts/`; 85 passed in the backend (comparison and decision tests on plain values, two series included, reading series from files, the probe timeout against a silent socket).
- `mise run test` (test database up): 122 passed, among them 8 new tests of the start-up checks and `/readyz` on real databases. With the identity comparison disabled on purpose, 2 tests failed and the rest passed; the comparison restored, all pass.
- On the development database, run as `dev:api`: `/healthz` 200 and `/readyz` 200; with `postgres` stopped, `/healthz` 200 and `/readyz` 503; after restart, 200.
- Red-test gate: the tests were written with the code and not approved by the arbiter beforehand; they were seen failing on the deliberate fault above.
- Review: one correctness reviewer read the diff. Its blocking finding (a series never applied hidden behind another that is ahead) was fixed with a test; its minor findings (a test of reading a multi-revision series, reading files off the event loop, a bound on the start-up read, a log line on a failed probe, a test of the probe's timeout) were fixed. Not run: the design and risk reviewers, and the arbiter.
