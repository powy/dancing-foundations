# test(db): give each test its own database, cloned from a per-worker template

- **Task ID:** 2026-12-12-1400Z_none_test-databases
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 4 of 17 on build/services-and-roles, base feat/database-migrations
- **Feature flag:** none

## Context
A backend test that needs a database now gets its own, migrated to every head and dropped afterwards, with real commits (ADR-0031). It is cloned from a template of its pytest-xdist worker, which is itself cloned from a migrated template the test server keeps. That template is named after a hash of every series of migrations and of `migrations/env.py`: a changed migration builds a new one, an unchanged one is reused, and CI, which starts on an empty in-memory server, builds it from scratch. A second fixture, `empty_database`, gives the roles with no tables to the tests that run the migrations.

The clone and drop helper creates and drops databases with the test-only administrator role, so it refuses what is not its own. It refuses a server whose port or database is the development one, a server that keeps its data safe or whose administrator is a superuser, and any name it does not give. It drops only a database it created, which it marks with a comment. Before a clone it ends the sessions left on the source, it never retries, and it holds an advisory lock per source so two workers never clone the same template at once. `mise run test` runs one worker per core. The run ends with the number and time of its clones, and the database CI job uploads the test server's log, where clone errors show. The baseline measurement ADR-0031 asks for is recorded in the record.

## Decisions made during the work
- To confirm: pytest-xdist 3.9.0 is added as a development dependency, pinned exactly. ADR-0030 and ADR-0031 name it, so no new record was written. The release is one day old, below the three-day waiting period Renovate applies to proposed updates; the previous release is the alternative if that matters.
- To confirm: older migrated templates are kept on the server rather than dropped when a newer one is built. Why: a second checkout sharing the server may still clone from one, and the server forgets them when it stops (ADR-0032). Alternative: drop every template of another hash, at the risk of breaking a run in another checkout.
- To confirm: the template's hash covers `migrations/env.py` and every file of each version folder (taken from the Alembic configuration), not the initialization script of the roles, which only changes with a new server.
- To confirm: the helper recognizes the test server by its configuration (port and database differ from the development ones) and by what it answers (`fsync` off, administrator not a superuser). An alternative was a marker database on the server. The check is on configuration and behavior so that it needs nothing created in advance.
- To confirm: the template is built under a temporary name and renamed when complete, under the lock, so a run that dies half-way leaves no template that looks finished.
- To confirm: the worker templates are cloned from the migrated template and from the server's empty database, with names carrying a random suffix, so the leftovers of a killed run never collide with a new one.
- To confirm: the baseline is added to ADR-0031 itself as a dated bullet, with no decision changed. Alternative: keep it only in this document. The thresholds (40 %, 10 s) are unchanged.
- To confirm: the durations cache that ADR-0031 mentions for a stable split across workers is not built. With one table the order of tests does not matter yet; it belongs to the stage that adds enough tests to need it.

## Findings
- The administrator role may end the owner role's sessions but not the application role's, nor a superuser's. A clone therefore ends the sessions of non-superusers only, and a test that leaks an application-role session still finds its database dropped, through the retries of the drop. The health check of the test service connects to `app_test` as a superuser every two seconds, which would have made a clone of the server's database fail now and then.
- PostgreSQL refuses to clone a database anyone else is connected to, and the administrator's own session counts as other for no one, so the helper connects to the `postgres` database and never to a template.
- A clone does not copy the comment or the rights on the database; both are set after the copy, and a failure between the two drops the new database at once.

## Open points
- Under `pytest-xdist` the clone time reported is the sum of the workers' times, while ADR-0031's 40 % is compared with the run's duration; read it as an upper bound when workers are many.
- Templates of older hashes accumulate on a long-lived test server until it is restarted.
- The helper checks the server when it connects (`administrator`); `clone_database` and `drop_database` trust the connection they are given.

## How to check
From a fresh checkout of the branch, with Docker running:

1. `mise run lint`, `mise run typecheck` and `mise run test:unit` pass.
2. `mise run test` starts the test services and runs the whole backend suite on one worker per core (90 tests); its last lines give the clones' count and time.
3. `mise exec -- uv run --locked --directory backend python tests/measure_clones.py` prints the median clone time of each strategy.
4. To see a fault caught: in `backend/tests/database_clones.py`, make `refusal_for_server` return `None` always, or skip the comment check in `drop_database`, and run `mise run test`: `test_the_helper_refuses_the_development_server` and `test_the_helper_refuses_to_drop_a_database_it_did_not_create` fail.

To verify on GitHub: the `database` job runs on a fresh runner, builds the migrated template from scratch, passes, and attaches the `postgres-test-log` artifact, also when it fails; the action that uploads it is referenced by its commit SHA, taken from the action's repository.

## Verification
- `mise run lint`, `mise run typecheck`: pass. `mise run test:unit`: 64 passed. `mise run test` (4 workers): 90 passed. `mise run scan:dependencies`: passes with the new dependency (MIT).
- Faults seen failing and blocking: the helper pointed at the development server, and the helper asked to drop a database it did not create, each by disabling its guard (2 tests failed, 27 passed); the CI test failed when the log step lost its `always()` condition.
- The tests that were written first were submitted to the arbiter, which asked for changes: an isolated test of the template rebuild that leaves the shared template alone, a stronger isolation test, a drop test with an application-role session left open, a test that the live server check is used, and a unique database name. All were made. It also asked for a proof that CI builds from scratch, given by the test of the `database` job in `scripts/tests/test_ci_workflow.py` and the existing test that the test server keeps its data in memory. The helper had already been written when the arbiter answered, so the red state was not shown on a separate commit; the two fault runs above show the guards fail.
- Baseline (ADR-0031): clone median 41 ms with `WAL_LOG`, 30 ms with `FILE_COPY`; the 16 clones of a serial run take 3 % of its 38.9 s; one test file runs in 3.5 s; parallel run 19 s. Far from the 40 % and 10 s thresholds.
- Review: three reviewers (correctness, design, risk) found no blocking finding. Fixed from the minor ones: the lock per source instead of one lock for all clones, cleanup of a clone that fails half-way, sessions of superusers and background workers left alone, the hash covering every file of a series, a fixed database name, one test that cloned before writing, and the cleanup of the worker templates. Left as they are, for later: the `str | None` shape of the refusal functions, a test copy of the migrations repeated in two files, an alias fixture, the two strategy strings of the worker templates, and the use of pytest's monkeypatch to set the migration variables.
