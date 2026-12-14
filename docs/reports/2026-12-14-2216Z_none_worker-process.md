# feat(backend): add the worker process with start-up checks and ordered shutdown

- **Task ID:** 2026-12-14-2216Z_none_worker-process
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 19 of 24 on build/services-and-roles, base feat/task-queue
- **Feature flag:** none

## Context
The queue now has a process to run its jobs. `python -m app.worker` starts as the API does: it reads the settings, runs the same identity and schema checks (`run_startup_checks`), refuses a wrong or late database with one log line and exit code 1 before fetching any job, closes the checks' engine, then runs Procrastinate's worker on its own pool. On `SIGINT` or `SIGTERM` the library stops fetching, lets running jobs finish within `APP_SHUTDOWN_TIMEOUT_SECONDS`, then asks them to abort; the pool is closed and the telemetry sent. The library's own command would skip the checks ADR-0080 asks for, so ADR-0103 (proposed) records the application's entry point. `mise run dev:worker` runs it, `mise run dev` starts it with the API and the frontend, and the end-to-end stack runs it from the production image after the migration. Procrastinate stays behind `platform/tasks`: `api.py` exposes `run_worker`.

## Decisions made during the work
- To confirm: ADR-0103 (proposed) replaces ADR-0035's example command (`procrastinate --app=… worker`) with `python -m app.worker`, because the library's command runs neither start-up check of ADR-0080 point 2. ADR-0035's text is left as it is. Alternative: keep the library's command and check inside each task.
- To confirm: no draining delay for the worker, and the same `APP_SHUTDOWN_TIMEOUT_SECONDS` as the API as the graceful timeout, so the existing check against the platform's grace period covers it. Alternative: a setting of its own.
- To confirm: the worker's pool keeps the library's default size (4 connections plus one listener). ADR-0010 asks for this to be settled when the worker is built; it is written in ADR-0103 as five connections per worker, with no setting yet. Alternative: pool settings now.
- To confirm: the worker swaps its connector into the queue's app with `replace_connector`, not the deprecated `with_connector`, so a job that defers another sees an open pool (a test fails with the deprecated method).
- To confirm: the connection string is the application URL with its driver name changed, and `-c timezone=UTC` is reused from `core/database.py`. A query value with a space would be altered by the URL rendering; none is used today.
- To confirm: `mise run dev`'s clean-start check still probes the API and the frontend over HTTP only; the worker's start in `dev` was seen by hand (below) and in the end-to-end stack by a test, not by that probe.
- To confirm: no spec exists for this item, so its tests carry no requirement ID.

## What was tried
Running the real-process worker tests against a first version that used `App.with_connector`: they passed, since no test deferred a job from a job. The reviewer's finding led to a test that fails with it.

## Findings
A job still running when the shutdown timeout ends is recorded as `aborted` and, with no retry strategy on its task, never runs again. ADR-0052 says a task is never silently lost, so the retry policy has to come with the stalled-job task of the queue's operations.

## Open points
- Not built, left to the queue's operations: the periodic retry of jobs a killed worker left in `doing` (ADR-0080 point 7), a retention of finished jobs, a policy for a job aborted by the shutdown timeout.
- An error other than a refusal (a wrong password, a pool that cannot open) ends the worker with Python's plain traceback rather than a JSON log line; the API's lifespan has the same path through uvicorn. Worth one edge handler with the first task.
- Procrastinate's own log lines carry job arguments and return values; tasks return nothing or identifiers only until a filter says otherwise.
- `docs/adr/0035` still shows the library's command.

## How to check
From a fresh checkout, with Docker running:
- `mise run setup`, then `mise run dev`: the log shows `[dev:worker]` and the library's "Starting worker" line next to the API and the frontend. Stop it with Ctrl-C.
- `mise run services:test`, then `mise run test`: `backend/tests/database/test_worker.py` runs the worker as a real process (behind, no identity, another project's, no URL; a running job finishing after `SIGTERM` while a job committed after it stays `todo`; a job outlasting the timeout ends `aborted`; a job deferring another).
- `mise run e2e`: the worker service starts after the migration and the new test reads its start line.
- `mise run test:image -- -k worker`: the image runs the worker as process 1 and `docker stop` ends it with exit code 0 within the grace period.
- `mise run lint`, `mise run typecheck`, `mise run test:unit`.

## Verification
- `mise run lint`, `mise run typecheck`: clean. `mise run test:unit`: 239 passed. `mise run test`: 302 passed. `mise run e2e`: 3 passed (suite plus the two stack tests). Image test of the worker: 1 passed.
- Seen failing on a deliberate fault: with the start-up check removed from the worker, the three refusal tests fail; with `with_connector` back, the deferral test fails.
- `mise run dev` run by hand: the worker started with the API (`/readyz` answered 200) and the process list showed `app.worker`.
- Red-test gate: the tests were written with the code, as the item is built without a plan; no arbiter verdict was asked.
- Review: correctness, design and risk reviewers, one round. One blocking finding (the deprecated connector, above), fixed with a test. Also fixed: the copied UTC option constant, the stale index and ADR format, the polling of the stack test, the exact status asserted for an aborted job, the compose comment. Left as open points or to confirm: the plain traceback on other errors, the pool size, log content of the library, the connection string's rendering, the test helper tidying suggested by the design review.
