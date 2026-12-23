# ADR-0211: The worker's entry point

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Operations
- **Related:** completes ADR-0035 (its example runs the library's command) and ADR-0080 (points 2 and 7)

## Context

ADR-0035 shows `dev:worker` as `procrastinate --app=… worker`, the library's own command. ADR-0080 asks the worker for the same start-up checks as the API (the project's identity and the schema's revisions) and for a stop sequence that ends within the platform's grace period. The library's command runs neither check: it would start on a database that is behind, and on another project's database.

## Options

| Option | Pros | Cons |
| --- | --- | --- |
| **The application's own entry point (chosen).** `python -m app.worker` runs the API's checks, then the library's worker | One set of checks for both processes; a refusal comes before any job is fetched; same shape as `app.serve` (ADR-0087) | The worker's options (queues, concurrency, polling) are written in code when a project needs one |
| The library's command (`procrastinate worker`), as ADR-0035 shows | Nothing to write | No start-up check: a worker on a database that is behind fails at its first job, not at its start |
| A check at the first run of each task | Needs no entry point | Late, repeated for each job, and the job is left half-run |
| Keeping the API's engine open for the worker's queries | One pool | The worker's pool is the library's and its jobs write through it; a second pool open for nothing holds connections against the budget of ADR-0010 |

## Decision

- **The worker is started by the application's own code**, `python -m app.worker` (`mise run dev:worker`, the image's `python -m app.worker`, the end-to-end stack's `worker` service), as the API is by `python -m app.serve` (ADR-0087). One process per container.
- **Order of a start:** settings, logs and telemetry; the engine reads the identity and the revisions (`run_startup_checks`, shared with the API) and is closed; only then the worker opens its own pool and takes jobs. A refusal is logged on one line and ends the process with exit code `1`, before any job is fetched.
- **Order of a stop** (`SIGINT` or `SIGTERM`, ADR-0080 point 7): the library stops fetching jobs and lets the running ones finish for `APP_SHUTDOWN_TIMEOUT_SECONDS`, then asks them to abort; the pool is closed, the telemetry is sent, and the process exits with `0`. The same two settings as the API bound it to the platform's grace period (`APP_PLATFORM_GRACE_PERIOD_SECONDS`). There is no draining delay: no load balancer routes to a worker.
- **Procrastinate stays in `platform/tasks/queue.py`.** `app.worker` calls `run_worker` of `platform/tasks/api.py`, which builds the worker's connector from the application role's URL, in UTC like every connection, and swaps it into the queue's app for the life of the worker (`replace_connector`: the library's other method copies the app and leaves each task pointing at the copy with no pool).
- **The tasks the worker runs are the ones registered on the queue's app** at import. How a platform module or a feature declares its task is decided with the first task: `queue.py` is private to `platform/tasks`, so the declaration goes through `api.py`.

## Consequences

- A deployment that migrates after the worker started keeps it running (as for the API); only a start is refused.
- **Not built yet, left to the queue's operations:** the periodic task that retries jobs a killed worker left in `doing` (ADR-0080 point 7), a retention of finished jobs (the library keeps them), and a policy for a job still running when the shutdown timeout ends: the library records it as `aborted` and, without a retry strategy on its task, never runs it again.
- The worker's pool takes the library's default size (4 connections, plus one for listening). Each task body also opens an application engine of its own for its run, so ADR-0010's connection budget counts six per worker until a setting says otherwise (`docs/connection-budget.md`).
- ADR-0035's example is a sketch: this record is the command's source of truth.

**Depends on:** ADR-0010, ADR-0035, ADR-0052, ADR-0053, ADR-0080, ADR-0087.

## Sources

- [Procrastinate, shutdown a worker](https://procrastinate.readthedocs.io/en/main/howto/advanced/shutdown.html)
