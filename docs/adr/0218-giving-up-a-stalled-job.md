# ADR-0218: Giving up a stalled job

- **Status:** Proposed
- **Date:** 2026-12-24
- **Topic:** Operations
- **Related:** amends ADR-0080 (point 7); ADR-0052, ADR-0053, ADR-0077, ADR-0079, ADR-0211

## Context

ADR-0080 says a periodic task finds the jobs of dead workers and retries them; ADR-0052 asks for bounded retries, then a definitive failed state. Neither says how many retries a stalled job gets, nor what happens to what it leaves behind. A task that fails on its last attempt ends its own work: an email's row is closed and its content cleared, an export is given up, a deletion writes its audit event. A worker that dies during that attempt runs none of this, so the row stays open, and its personal data is never purged (ADR-0079).

## Options

| Option | Pros | Cons |
| --- | --- | --- |
| **The task's own limit, and a `give_up` the task declares (chosen)** | A job has the same number of attempts whether they fail or their worker dies; each task ends its own work, in its own module | A task with something to end has two ways to reach it, and must make it idempotent |
| One limit for every task, the job only marked failed | Nothing to declare | Cuts the tasks that allow more, and leaves rows and personal data behind |
| A purge of rows left open too long, one per table | Catches every cause | A second lifecycle to define for each table; no audit event; the person waits for the purge's delay |

## Decision

- A stalled job runs again while its task's own retries allow it, and 10 times at most: a job that kills its worker would kill each next one.
- A task that declares no retries, or that the worker does not know, gets 3. No retries means a failure is final; a dead worker is not a failure of the task.
- On the last attempt, the task's `give_up` runs first, then the job ends as failed. It is idempotent, since the handler may have done the same just before the worker died.
- A `give_up` that raises leaves the job as it is, for the next run a minute later. A job whose arguments the task cannot read ends as failed with an error in the log: no later run of that worker could read them.
- A job with attempts left whose queueing key a newer job holds cannot be put back: it ends as failed without `give_up`, since the newer job does the work.

## Consequences

A new task that ends something on its last attempt declares its `give_up`. One that always raises keeps its job, and the job's lock, until it is corrected; each run logs the error.

A worker is taken for dead after 30 seconds without a heartbeat. One that comes back after that can find its work given up: finished work is never undone, but an export then has to be requested again, and an email can be recorded as failed though it was delivered.
