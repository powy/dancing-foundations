# ADR-0080: Startup, health checks and shutdown

- **Status:** Accepted
- **Date:** 2026-12-05 (converted from the earlier register; its history is in the [changelog](changelog.md))
- **Topic:** Operations

*Reviewed by a second opinion, whose corrections are included: an asymmetric schema check, a draining delay, nested timeouts, automatic recovery of stalled jobs.*

**Why it matters.** Several decisions already cover part of the process lifecycle: settings validated at startup (ADR-0047), legal placeholders refused in production (C09), configuration check (ADR-0074), a single migration runner (ADR-0075), HTTP clients opened and closed in the lifespan (ADR-0065), idempotent tasks (ADR-0052). This decision adds what they leave open: whether the code matches the database, how the platform knows the process is usable, and how it stops without cutting requests or abandoning tasks during a deployment.

**1. Schema check at startup, in both directions.** The API and the worker compare the database's Alembic revisions with the code's. There are two series of migrations, the application's and the authentication package's (ADR-0011); each is compared separately, since one can be ahead while the other is behind, and the strictest result applies.

| Database state | Behavior |
| --- | --- |
| Another project's database, or no identity recorded | Refuses to start (see below) |
| Behind the code (a revision the code knows, but not the latest) | Refuses to start: a forgotten migration would otherwise only show at the first request touching a missing column |
| Ahead of the code (a revision unknown to the code) | Starts, with a warning in the logs that names the unknown revision |
| At the code's revision | Starts |

**Which database this is.** "A revision unknown to the code" is read as "ahead", but it also describes the wrong database: two projects derived from this foundation share its first migrations, so one started on the other's database by a configuration mistake would see known revisions followed by unknown ones, and start.

| Option | Pros | Cons |
| --- | --- | --- |
| **Identity check (chosen).** The database stores the project's name in a one-row table; at start-up, a different or missing name refuses to start | Refuses the costly accident, one project writing in another's database, for a few lines of code; deployments are unaffected | A derived project must set its own name (decided with the derivation of a project) |
| Warning only | Nothing to build | The wrong database starts, with one log line |
| Compatibility marker: each migration records the oldest code version that can run with it | Also refuses code too old for the database | Every migration must maintain the marker; a wrong marker blocks a deployment or a rollback; ADR-0075 already bounds this case by its rules. Kept as a possible later addition |

**What the check proves.** It proves that the migrations are recorded as applied in the right project's database. It does not prove that every table or function still exists, and it supports the previous release only, the window ADR-0075 guarantees. It is a guard against a forgotten migration and a wrong database, not a verification of the whole schema.

A strict equality check would break deployments without downtime (ADR-0075): after a migration, an older container restarting (crash, scaling) would refuse to start, and a code rollback without undoing the migration would leave nothing running. Starting ahead of the code is safe because ADR-0075 keeps migrations compatible with the previous version of the code (add first, remove one release later; `main`'s tests run against the PR's schema).

**2. The same startup checks for the worker.** The refusal to start in production on unsafe configuration (demo values, default secrets, legal placeholders, durations below their floor: C09, ADR-0074, ADR-0079) and the schema check apply to the worker as well as the API. The worker also opens and closes the same clients for external services (ADR-0065) with its process, since FastAPI's lifespan does not run there.

**3. Two health endpoints.**

| Endpoint | Answers | Checks |
| --- | --- | --- |
| `/healthz` (liveness) | The process is alive | Nothing external. If it checked the database, a database outage would restart every container in a loop |
| `/readyz` (readiness) | The process can receive traffic | The database answers within a short timeout (one to two seconds, so a slow database does not hang the probe), and the process is not shutting down |

On a platform with a single probe: `/healthz` if the probe restarts the process, `/readyz` if it routes traffic.

**4. Shutdown order.** On `SIGTERM`:

1. `/readyz` starts failing, and open streams are told to close (ADR-0009). A stream is a request that never ends on its own: if it is only closed after the others, it consumes the whole timeout.
2. A draining delay of a few seconds, so the load balancer sees the failing probe and stops sending requests. Without it, uvicorn stops accepting connections at once and requests still routed to it fail. The delay is set in the platform when it offers one (a pre-stop hook or equivalent, ADR-0040). Not every host does, so the application also handles it itself: uvicorn has no setting for such a delay, and FastAPI's lifespan shutdown runs too late, after the connections are closed. The process therefore handles `SIGTERM` in its own code: the handler sets the readiness flag to "not ready", waits the draining delay, and only then tells uvicorn to stop (how the handler replaces uvicorn's own: ADR-0087). This requires **one uvicorn process per container**: with several, a parent process receives the signal and this order cannot be controlled. More capacity means more containers, and the number of processes in the connection budget of ADR-0010 is then the number of containers. Relying only on the platform's delay was the alternative; it would leave the hosts without one cutting requests at each deployment.
3. Requests in progress finish within uvicorn's graceful shutdown timeout.
4. HTTP clients and the database pool are closed (ADR-0065).

**5. Nested timeouts.** Draining delay plus uvicorn's shutdown timeout stays below the platform's grace period, and likewise for the worker. `docker stop` kills the process after 10 seconds by default, so an application timeout of 30 seconds is never reached unless the platform's grace period is raised too.

**6. The signal reaches the process.** The Dockerfile uses the exec form of `CMD` or `ENTRYPOINT`. Started through a shell, the process does not receive `SIGTERM`, and none of the above happens.

**7. Worker shutdown and stalled jobs.**

- On `SIGTERM`, the Procrastinate worker stops fetching new jobs and lets running jobs finish within `shutdown_graceful_timeout`. After it, the worker asks running jobs to abort. A job that ignores the request blocks the shutdown, so long jobs check for abort requests between steps.
- A killed worker leaves its jobs in the `doing` state, and Procrastinate does not retry them on its own. A periodic task, protected by a queueing lock, finds stalled jobs (workers whose heartbeat has stopped) and retries them; idempotency (ADR-0052) makes the retry safe. The retry is bounded by the task's own number of retries, 10 at most, so a job that kills its worker does not kill each next one; a task that declares none is still retried 3 times, since a dead worker is not a failure of the task. A job whose worker died on its last attempt ends as failed, after its task has ended what the job leaves behind (an email's content, an export, an audit event), as it does when that attempt fails; if that cannot be done, the next run tries again. The manual retry of ADR-0074 remains for other cases.

**8. Test.** One test, on a real process: a request in progress completes while the process shuts down; and, with a stream open, `/readyz` fails before the server refuses connections.

**Depends on:** ADR-0009, ADR-0040, ADR-0047, ADR-0052, ADR-0053, ADR-0065, ADR-0074, ADR-0075, ADR-0079, ADR-0087, C09.

## Sources

- [Procrastinate, shutdown a worker](https://procrastinate.readthedocs.io/en/main/howto/advanced/shutdown.html)
- [Procrastinate, retry stalled jobs](https://procrastinate.readthedocs.io/en/main/howto/production/retry_stalled_jobs.html)
