# feat(backend): add the queue's upkeep tasks and the retention registry

- **Task ID:** 2026-12-14-2241Z_none_queue-operations
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 20 of 24 on build/services-and-roles, base feat/worker-process
- **Feature flag:** none

## Context
A worker that is killed leaves its job in the `doing` state, and the queue's library never retries it. Two periodic tasks of the worker now keep the queue in order: `retry_stalled_jobs` runs every minute and sends back to the queue the jobs of a worker whose heartbeat stopped for 30 seconds, and `remove_finished_jobs` runs daily and deletes succeeded, failed, canceled and aborted jobs 30 days after their last event, never one that is waiting, running or retryable (ADR-0080 point 7, ADR-0079). Each has a queueing lock named after it, so a slow run is never doubled. The retention registry (`core/retention.py`) declares, for every table of the schema, either a delay with its start and purge condition or the lifecycle of a permanent table, and a database test fails on a table with no entry and on an entry with no table. The practices of the queue (no transaction held while a job waits on a service, short task bodies, stable task names) are written in `backend/AGENTS.md` and the first one is checked by a test that reads the sessions of the database while a job waits.

## Decisions made during the work
- To confirm: finished jobs are kept 30 days by a constant in `core/retention.py`, not a setting. Alternative: an `APP_` setting passed to the worker.
- To confirm: the stalled threshold (30 seconds, the library's default for a worker's heartbeat) and the schedules (every minute; daily at 03:17) are fixed in `operations.py`. Alternative: settings.
- To confirm: a job ended `aborted` by the shutdown timeout stays final, and no default retry policy is added to tasks. ADR-0052 asks for bounded retries, which are a per-task strategy that belongs with the first real task. A job aborted that way is lost until a manual retry.
- To confirm: `enqueue` returns `AlreadyQueued(task.name)` when the task's own queueing lock refuses a job (the upkeep tasks have one), where it used to fail an assertion. Alternative: raise.
- To confirm: a stalled job already started 3 times ends `failed`, as does one whose queueing key a newer waiting job holds (it could not be put back, and its lock would block the newer job); each job is handled on its own. The limit of 3 is a constant. Alternative: the task's own retry strategy, which does not exist yet.
- To confirm: the test of a killed worker runs the upkeep's function through a test task with a 5-second threshold, not the registered task with its 30 seconds, to keep the test short. A second test shows that a starting worker runs the registered task, which it defers for the tick it finds due.
- To confirm: the registry lives in `core/`, as one table, though the tables belong to platform modules; the levels forbid `core` to import them, and ADR-0079 asks for one table. The queue's `procrastinate_events` follows its job; `procrastinate_periodic_defers` and `procrastinate_workers` are declared permanent with their lifecycle.
- To confirm: no spec exists for this item, so its tests carry no requirement ID.
- Recorded in the agent log: the three first choices above.

## Findings
A worker that starts defers the periodic tick it finds due, so tests that count the jobs of the queue see the upkeep's own jobs; the helper that lists jobs of a test keeps those that carry a label. A job inserted by hand with a final status has no event and is never deleted by the removal: tests write the event too.

## Open points
- The purge of every other category of ADR-0079 is for the task that creates its table.
- The stalled threshold (30 s) is shorter than a worker's possible shutdown (`APP_SHUTDOWN_TIMEOUT_SECONDS` up to the platform's grace period), during which its heartbeat has stopped: a long drain could see its job retried beside it. The settings do not tie the two yet.
- The queueing key stops a second sweep from waiting, not from running beside a running one; each run is short.
- The no-transaction test waits on a sleep, so it proves the library's handling, not a task's own code; the first task that calls a service should add its own.
- The helpers of the worker tests moved to `tests/worker_processes.py`, shared by the two test files.

## How to check
From a fresh checkout, with Docker running:
- `mise run services:test`, then `mise run test`: `tests/database/test_queue_operations.py` kills a worker with `SIGKILL` while it runs a job, starts another, and sees the job retried and succeeded with two attempts; a live worker's job is not retried; no session is `idle in transaction` while a job waits; the removal deletes the four finished kinds after 31 days and keeps a recent one, a waiting one and one of a live worker; every table of the migrated database is in the registry.
- `mise run test:unit`: `tests/test_queue_schedules.py` (registration through the task interface alone, queueing locks, schedules, registry entries).
- `mise run lint`, `mise run typecheck`, `mise run e2e`.

## Verification
- `mise run lint`, `mise run typecheck`: clean. `mise run test:unit`: 246 passed (backend) and 619 (scripts). `mise run test`: 319 passed. `mise run e2e`: 3 passed.
- Seen failing on a deliberate fault: with the retry call removed from `retry_stalled`, the killed-worker test fails (the job stays `doing`); a table created outside the registry is named by the registry test.
- Red-test gate: the tests were written with the code, as the item is built without a plan; no arbiter verdict was asked.
- Review: correctness and risk reviewers, one round. Fixed: one failing retry stopped the others and a job could be retried without end (now per job, bounded, with tests); the no-transaction test could not fail (it read another role's sessions, now read as the application role, with a control that sees an open transaction); the live-worker test could not fail (now a running job of a fresh worker, swept from another worker); the minute-boundary race of the registered-task test; the defaults of the registered tasks are tested; two inaccuracies in `backend/AGENTS.md`. Left as open points: the shutdown versus stalled threshold, the queueing key not stopping a parallel run, `AlreadyQueued` naming the task for a task's own key.
