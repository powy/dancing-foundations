# ADR-0177: Background jobs in Rust: apalis on PostgreSQL behind our interface, accepted only after a proof; our own queue as the fallback

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Background work
- **Related:** spec decision RUST-D10. The Rust counterpart of ADR-0053 (Procrastinate). The contract of ADR-0052 applies unchanged

**What is decided.** Which engine runs background jobs in the Rust backend. The contract is not reopened: at-least-once execution, idempotent tasks, enqueue in the business transaction, recovery of abandoned jobs, bounded retries ending in a failed state, a lock key and a queueing key, delayed and periodic tasks, visible status (ADR-0052). The criteria are ADR-0053's: no extra infrastructure, async, atomic enqueue, the contract, maturity.

**This is the weakest part of the Rust ecosystem for this foundation, and the record says so.** Python has Procrastinate, Elixir has Oban, Go has River, Node has pg-boss: each a well-known PostgreSQL queue. Rust has several young ones and no settled standard. Every figure below was read on 2026-12-14; several cells could not be verified from documentation and are marked.

| Option | Version (date), downloads in 90 days | Enqueue in the caller's SQLx transaction | Retries, recovery, scheduling | Maturity and limits |
| --- | --- | --- | --- | --- |
| **apalis with apalis-postgres** | 1.4.0 (2026-12-12) / 1.2.0 (2026-11-22); 536,000 | Yes: the push takes an executor (`push_tasks(&mut *tx, …)`) | Orphaned jobs re-enqueued; delayed jobs (`run_after`); cron through a companion crate; retry policy as a layer. Lock key, queueing key, the definitive failed state and graceful stop: **not verified** | The most used; reached 1.0 in 2026; an organization, not one person; a general job framework with several backends, so more concepts than a queue needs |
| graphile_worker (Rust port of Node's Graphile Worker) | 0.15.0 (2026-11-24); 132,000 | Yes: jobs are added through an executor or a SQL function | Bounded attempts; job key (deduplication) and named queues (one job at a time per name), which are the queueing key and the lock key; cron; graceful stop; optional heartbeat. Backoff details not verified | A schema proven for years by the Node original; the port has one maintainer and is 0.x; it installs its own schema, to reconcile with ADR-0081's roles |
| riverqueue (Rust client of Go's River) | 0.6.0 (2026-11-05); 14,000 | Yes | Retry policy; rescuer for stuck jobs; periodic jobs | Backed by River's authors, but first released in October 2026: too young to depend on today; to watch |
| underway, pgmq client | 0.2.0 (July 2025) / 0.33.7 | Yes, but both are built on SQLx 0.8 | — | Cannot share a SQLx 0.9 transaction (ADR-0172); pgmq is a message queue with no worker, retries or schedule |
| sqlxmq, fang, backie | 0.6.0 (May 2025) / 0.11.0 / archived | Varies | — | Little activity; not for a new foundation |
| **Our own queue: a `jobs` table, `FOR UPDATE SKIP LOCKED`, a polling worker (the fallback)** | — | Yes, by construction: an `INSERT` on the caller's connection | Everything written and tested by us: recovery, retries, keys, schedule | Full control, and the whole contract is our code and our bugs, as ADR-0053 said; in Rust it is a few hundred lines on well-known SQL |
| A broker (Redis, RabbitMQ, NATS) with an outbox | — | Only through an outbox and a relay | Rich | A new service in every environment, which ADR-0053 refused |
| Sharing Procrastinate's tables from Rust | — | — | — | No Rust client exists; a Rust worker speaking Procrastinate's protocol would be our own queue on someone else's schema |

**Chosen: apalis-postgres behind the task interface, on condition that it passes the proof below; otherwise our own queue.** The reasoning is ADR-0053's, with the weights the Rust situation gives:

- **Prefer a maintained library when one fits,** because recovery, retries and scheduling are easy to get subtly wrong. apalis is the one with the most users and a stable major version.
- **Do not trust it on its documentation.** Four points of the contract could not be confirmed by reading. They are tested before anything depends on the engine, exactly as ADR-0053 tests Procrastinate's atomic enqueue first.
- **The fallback is cheaper here than in Python.** The interface (`enqueue(tx, task, arguments)`, task declaration, test mode) hides the engine, so the fallback changes no caller. A queue of our own is a known design (Brandur's job drain, the SQL of Graphile Worker and River), and its tests are the same proof list.
- **graphile_worker is the alternative to take before our own queue** if apalis fails only on the two keys, which graphile_worker has natively.

## The proof, run before the first task is written

The first six are ADR-0053's proof and the proofs of the base's own task mechanism; all are named cases (`CASE-…` of `contract/behavior-cases.md`, ADR-0124).

1. A block that rolls back leaves no job; one that commits leaves exactly one; another connection sees neither before the commit.
2. A killed worker's job is run again, within a bounded time.
3. A failing task is retried with growing delays, a bounded number of times, then stays in a failed state that can be listed and retried by hand (ADR-0074).
4. A failure marked permanent fails at once.
5. Two jobs with the same lock key never run at the same time; a second enqueue with the same queueing key while one is pending is refused without breaking the caller's transaction (a savepoint).
6. A delayed job runs at its time; a periodic task fires once per period with two workers running.
7. On `SIGTERM` the worker stops fetching, lets running jobs finish within the timeout, then asks them to stop (ADR-0080 point 7).
8. The engine's schema installs on an empty database and upgrades an existing one, with the owner role creating and the application role using (ADR-0081).
9. Trace context, organization and initiating account stored with the job reach the task (ADR-0052).

A point the engine lacks but the interface can add cleanly (a queueing key as a unique partial index on our own side table, for example) is added there. A point it cannot meet sends the decision to the next option. The result of the proof is recorded in this file when it is run.

## Rules, whichever engine

- **The queue's tables are private to the backend** (ADR-0121): they are listed by name in `contract/schema-exclusions/rust.txt`, with SQLx's bookkeeping tables, and nothing else is. Queued jobs are never portable: they do not survive a change of backend, which is not a supported feature anyway.
- **Outside the engine, a job has neutral words.** Any route of the operator API, any command and any screen that shows a job uses the statuses `pending`, `running`, `succeeded`, `failed`, `canceled`, and nothing else. `stalled` is not a status: it is a boolean on a `running` job whose worker is gone (no heartbeat within the recovery delay). A job identifier is opaque text. A job seen from outside therefore has at least these fields: `id` (opaque text), `status` (one of the five), `stalled` (boolean) and `created_at`; a surface may add its own (the operator API does). The task interface does the mapping, so the engine's words never leave it:

  | Seen outside | apalis state (to confirm in the proof; names from memory) | Our own queue |
  | --- | --- | --- |
  | `pending` | Pending, Scheduled, and a failed attempt waiting for its retry | `queued`, `scheduled`, `retrying` |
  | `running` | Running | `running` |
  | `succeeded` | Done | `done` |
  | `failed` | Failed, once attempts are used up or the failure is permanent | `failed` |
  | `canceled` | Killed, when asked by an operator | `canceled` |
  | `stalled: true` | Running, with a worker that no longer reports | `running`, lock older than the recovery delay |

  If the engine cannot tell "canceled" from "failed", or cannot show a stalled job before re-enqueueing it, the side table of the interface records it. Retry, cancel and replay keep the semantics of ADR-0074.
- **The schema is created by the migration step** (ADR-0173): from frozen SQL files recorded with the library's version when the engine ships SQL, as ADR-0053 does; otherwise by the engine's own installer called from `app migrate` under the owner role, followed by explicit grants. A test fails when the installed library version has schema changes the repository has not recorded.
- **Upgrades of the engine are never merged automatically** and follow ADR-0053's two-release order when a schema change is not backward compatible.
- **The email outbox, the task kinds (asked-for work or completion of a committed intent), identifiers-only arguments parsed by a typed model, chained multi-step tasks, short worker transactions and retention of finished jobs** are ADR-0041, ADR-0052, ADR-0053 and ADR-0079 unchanged.
- **Operations on jobs** (list, show, retry, cancel) are operations of the operator API (ADR-0190); the command line only has "run a periodic task now" from the required set of `contract/commands.md`. Both go through the task interface, never the engine's tables directly, so they survive a change of engine (ADR-0074).
- **Durable workflows.** ADR-0053 names DBOS Transact as the path for projects dominated by long multi-step work. No Rust edition of it was looked for in this study; a Rust project with that need decides it then.

**Depends on:** ADR-0041, ADR-0052, ADR-0053, ADR-0074, ADR-0079, ADR-0080, ADR-0081, ADR-0121, ADR-0124, ADR-0172, ADR-0173, ADR-0190.

## Sources

- [apalis](https://github.com/apalis-dev/apalis) (1.4.0) and [apalis-postgres](https://github.com/apalis-dev/apalis-postgres) (1.2.0)
- [graphile_worker for Rust](https://github.com/leo91000/graphile_worker_rs) (0.15.0) and [its `WorkerUtils`](https://docs.rs/graphile_worker/latest/graphile_worker/struct.WorkerUtils.html)
- [riverqueue for Rust](https://docs.rs/riverqueue/latest/riverqueue/) and [River](https://github.com/riverqueue/river)
- [underway](https://github.com/maxcountryman/underway), [pgmq](https://github.com/pgmq/pgmq), [sqlxmq](https://github.com/Diggsey/sqlxmq), [fang](https://github.com/ayrat555/fang), [backie (archived)](https://github.com/rafaelcaricio/backie)
- [Procrastinate, discussions (stored procedures and other languages)](https://procrastinate.readthedocs.io/en/stable/discussions.html)
- [Brandur, Transactionally staged job drains in Postgres](https://brandur.org/job-drain)
- [PlanetScale, Keeping a Postgres queue healthy](https://planetscale.com/blog/keeping-a-postgres-queue-healthy)

## Consolidation notes

Changed on 2026-12-14 to follow the rulings of `RECONCILIATION.md`, a file that is not in the repository.

- **R11:** added the neutral job statuses (`pending`, `running`, `succeeded`, `failed`, `canceled`), `stalled` as a boolean, the opaque identifier, the fields of a job seen from outside (`id`, `status`, `stalled`, `created_at`, as the coordinator aligned them), and the mapping from the engine's states. The apalis state names in the table were written from memory and are confirmed in the proof.
- **R1, R6:** the engine's objects are listed in `contract/schema-exclusions/rust.txt`.
- **R7:** queued jobs are never portable.
- **R10:** the command line has only "run a periodic task now"; list, show, retry and cancel are operator API operations.
- **R20, R4:** ADR-0170 became ADR-0121 here (private tables) and ADR-0175 became ADR-0124; named cases are `CASE-` identifiers.
- section H of that file: a job seen from outside has "at least" the four fields; a surface may add its own, H1. `app` in this record is the working name of the executable (ADR-0171), H2.
