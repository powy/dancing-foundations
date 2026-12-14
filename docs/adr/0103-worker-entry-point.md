# ADR-0103: The worker's entry point

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Operations
- **Related:** completes ADR-0035 (its example runs the library's command) and ADR-0080 (points 2 and 7)

## Context

ADR-0035 shows `dev:worker` as `procrastinate --app=… worker`, the library's own command. ADR-0080 asks the worker for the same start-up checks as the API (the project's identity and the schema's revisions) and for a stop sequence that ends within the platform's grace period. The library's command runs neither check: it would start on a database that is behind, and on another project's database.

## Decision

- **The worker is started by the application's own code**, `python -m app.worker` (`mise run dev:worker`, the image's `python -m app.worker`, the end-to-end stack's `worker` service), as the API is by `python -m app.serve` (ADR-0087). One process per container.
- **Order of a start:** settings, logs and telemetry; the engine reads the identity and the revisions (`run_startup_checks`, shared with the API) and is closed; only then the worker opens its own pool and takes jobs. A refusal is logged on one line and ends the process with exit code `1`, before any job is fetched.
- **Order of a stop** (`SIGINT` or `SIGTERM`, ADR-0080 point 7): the library stops fetching jobs and lets the running ones finish for `APP_SHUTDOWN_TIMEOUT_SECONDS`, then asks them to abort; the pool is closed, the telemetry is sent, and the process exits with `0`. The same two settings as the API bound it to the platform's grace period (`APP_PLATFORM_GRACE_PERIOD_SECONDS`). There is no draining delay: no load balancer routes to a worker.
- **Procrastinate stays in `platform/tasks/queue.py`.** `app.worker` calls `run_worker` of `platform/tasks/api.py`, which builds the worker's connector from the application role's URL, in UTC like every connection.
- **Tasks are registered on the queue's `App`** (`app.platform.tasks.queue.app`); the worker runs the tasks registered in the process that imported them. How a platform module or a feature declares its tasks at import is decided with the first task.

## Alternatives considered

- **The library's command** (`procrastinate worker`), as ADR-0035 shows: no start-up check, so a worker on a database that is behind fails at its first job instead of at its start.
- **A second check inside a task's first run:** late, repeated for each job, and it leaves the job half-run.
- **Keeping the API's engine open for the worker's queries:** the worker's pool is the library's, and its jobs write through it; a second pool open for nothing holds connections against the budget of ADR-0010.

## Consequences

- A deployment that migrates after the worker started keeps it running (as for the API); only a start is refused.
- Replacing the library's command means the worker's options (queues, concurrency, polling) are written in `run_worker` when a project needs one.
- ADR-0035's example is a sketch: this record is the command's source of truth.
