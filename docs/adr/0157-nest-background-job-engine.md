# ADR-0157: Background job engine of the Nest.js backend: pg-boss, behind the task interface

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Background work
- **Related:** spec decision NEST-D12. The TypeScript counterpart of ADR-0053 (Procrastinate). The contract of ADR-0052 applies unchanged

**What is decided.** Which engine runs background work in the Nest.js backend. The guarantees are those of ADR-0052 and do not depend on the language: at-least-once execution, idempotent tasks, and a task enqueued in the same transaction as the business change. The criteria are those of ADR-0053: no extra infrastructure, enqueue on the business transaction's connection, the rest of the contract (abandoned tasks, bounded retries, exclusion, scheduling, visibility), maturity.

The queue's tables are private to each backend (ADR-0121) and listed in `contract/schema-exclusions/nest.txt`: nothing requires the Nest.js queue to look like Procrastinate's. What is shown outside the engine is shared (see *Jobs seen from outside*).

Versions and weekly downloads (week of 6 to 12 December 2026) were read on 2026-12-14.

| Option | Extra infrastructure | Enqueue in the business transaction | Retries, abandoned tasks, exclusion, scheduling | Maturity and limits |
| --- | --- | --- | --- | --- |
| **pg-boss 12 (chosen)** | None (PostgreSQL 13+) | Yes, documented: `send()` takes a `db` option, and `fromDrizzle(tx, sql)` runs the insert in the caller's transaction; "if the transaction rolls back, every pg-boss operation run through the adapter rolls back with it" | Retry limit, delay and backoff per queue or job; dead-letter queue; expiry of a job that does not finish; queue policies (`short`, `singleton`, `stately`, `exclusive`) and singleton keys for exclusion; cron schedules; delayed jobs | MIT; 6.2 million downloads a week; released very often (12.41.0 on 4 December 2026); uses `pg`, the driver of ADR-0153. One main maintainer; a paid "Pro" edition exists beside it; recent releases fixed SQL-escaping flaws, so it is kept current |
| Graphile Worker 0.18 | None (PostgreSQL 12+) | Yes, in the simplest way: `graphile_worker.add_job(...)` is a SQL function, callable in any transaction | Exponential backoff, up to 25 attempts by default; `job_key` against duplicates; a queue name runs its jobs one at a time; crontab with backfill; low latency through `LISTEN/NOTIFY` | "Production ready" but still 0.x; 1.5 million downloads a week; community-funded. How fast a killed worker's job is taken back could not be verified |
| BullMQ 6 | Redis by default; a PostgreSQL backend since version 6 (July 2026) | Not documented for the PostgreSQL backend | The richest feature set and tooling; the name NestJS's own queue module (`@nestjs/bullmq`) is built for | With Redis: the dual write ADR-0053 describes, and a service the foundation does not have. With PostgreSQL: new, slower by its own account, and without the one property that decides here |
| DBOS Transact for TypeScript 5.7 | None (PostgreSQL) | Yes | Durable workflows, as in ADR-0053's comparison | The same trade as in the base: a programming model with a determinism rule. The path for a project dominated by long multi-step work |
| Home-made queue (`FOR UPDATE SKIP LOCKED`) | None | Yes | Everything to write and test | The fallback of ADR-0053, unchanged |

**Justification.** The reasoning of ADR-0053 carries over line by line: a queue in PostgreSQL gives atomic enqueue with no outbox and no relay, and a foundation that starts small projects does not need a broker. Between the two PostgreSQL queues, pg-boss covers more of the contract out of the box (dead letters, expiry, exclusion policies) and documents the transactional adapter for the chosen data library; Graphile Worker's SQL function is the more elegant enqueue and stays the alternative behind the same interface. BullMQ is what a NestJS developer expects to see, which is worth saying in the record: it is not chosen because the property the base cares most about is the one it does not offer.

**The interface** is the base's, in TypeScript (`platform/tasks/api.ts`):

```ts
export const sendOutboxEmail = defineTask({
  name: "email.send_outbox",
  kind: "committed_intent",              // or "account_work" (ADR-0052)
  arguments: z.strictObject({ outbox_id: uuid }),
  retry: { limit: 5, backoff: true },
  lockKey: (args) => args.outbox_id,     // optional
});

await this.tasks.enqueue(tx, sendOutboxEmail, { outbox_id });
```

**Rules** (those of ADR-0053, restated for this engine).

1. **`enqueue` requires the caller's transaction handle.** There is no other way to enqueue; forgetting it is a type error.
2. **The adapter never commits or rolls back** what it receives.
3. **A failed enqueue fails the operation.** "Already queued" (a job refused by a singleton key) is a normal result and leaves the transaction usable; how pg-boss reports it, and whether a savepoint is needed, is confirmed by a test.
4. **Arguments are identifiers only**, parsed by the task's schema when the job runs (a trust boundary, ADR-0047). The organization, the initiating account and the trace context travel with the job.
5. **The two kinds of task** of ADR-0052 are declared, and the worker's wrapper applies the matching check before the handler runs.
6. **Outcomes.** A handler that returns a business outcome ends the job as completed and logs it; a thrown failure goes to the retry policy; an invalid argument fails at once (ADR-0091, rule 5).
7. **Operations commands and the operator API's job routes** use pg-boss's own functions (retry, cancel, resume), never its tables (ADR-0074, ADR-0190). Only the required command set of `contract/commands.md` exists as commands ("run a periodic task now" is the one about jobs); listing, retrying and canceling jobs is the operator API's work.
8. **Tests** run tasks in process by default; the acceptance test below runs against the real engine.

**Proof, before anything relies on it.** The acceptance test of ADR-0053, unchanged: a business transaction that rolls back leaves no job; one that commits leaves exactly one; another connection sees neither the row nor the job before the commit; the job then runs in a real worker. Then: a killed worker's job is run again within the configured expiry; a job that fails past its limit ends failed and visible. Every pg-boss upgrade must pass these. **If the first fails,** the fallback is the base's: an outbox table relayed to the queue, behind the same `enqueue`.

**The worker process** (`node dist/worker.js`): a NestJS standalone application (no HTTP listener), with the same start-up checks as the API (ADR-0080), the same clients for external services, and a small HTTP listener for `/healthz` and `/readyz` only if the host needs a probe. On `SIGTERM` it stops fetching, lets running jobs finish within the graceful timeout, then stops; long handlers check for the stop request between steps.

**To settle when the queue is built.**

- **Where pg-boss's schema comes from** (ADR-0154, rule 7): frozen SQL run by a migration, or pg-boss's own installer in the release step. The application role must not need the right to create or alter the queue's tables at run time (ADR-0081), so automatic migration at start (`migrate: true`) is off in the API and the worker.
- **The exact mapping of the lock key and the queueing key** of ADR-0052 onto queue policies and singleton keys.
- **Wake-up latency.** Whether workers are notified or poll could not be verified; if they poll, the interval is a setting, and the end-to-end tests' waits account for it.
- **Retention** of finished jobs, declared in the retention registry (ADR-0079).

**Jobs seen from outside.** Any command, operator route or screen that shows a job uses the shared words, never pg-boss's:

| Shared status | pg-boss state |
| --- | --- |
| `pending` | `created`, `retry` (waiting for its first or next attempt, delayed jobs included) |
| `running` | `active` |
| `succeeded` | `completed` |
| `failed` | `failed` (retry limit reached, or sent to the dead-letter queue) |
| `canceled` | `cancelled` |

- A job shown outside has at least four fields: `id` (opaque text), `status` (one of the five words above), `stalled` (boolean) and `created_at`. A surface may add its own (the operator API does).
- `stalled` is not a status. It is a boolean on a `running` job: true when the job is `active` but past its expiry, so its worker is gone and pg-boss has not taken it back yet.
- A job identifier is opaque text (pg-boss's UUID, never parsed by a client).
- One function in `platform/tasks/` does this mapping; a test covers every pg-boss state, and fails on a state the pinned version adds. The state names above are to confirm on the pinned version.

**Parity with the base.** Same guarantees, different engine and tables. Two differences remain, both accepted: abandoned jobs are recovered by expiry, where Procrastinate needs the periodic task of ADR-0080; upgrades follow pg-boss's own schema versioning, so the two-release sequence of ADR-0053 is re-examined at the first upgrade that changes its schema.

**When to revisit.** As in ADR-0053: long multi-step workflows move to DBOS Transact; throughput beyond PostgreSQL moves to a broker with an outbox. If pg-boss's free edition loses a feature the contract needs, Graphile Worker replaces it behind the interface.

**Depends on:** ADR-0047, ADR-0052, ADR-0053, ADR-0074, ADR-0079, ADR-0080, ADR-0081, ADR-0091, ADR-0121, ADR-0153, ADR-0154, ADR-0190.

## Sources

- [pg-boss releases](https://github.com/timgit/pg-boss/releases)
- [pg-boss, adapters (transactional `db` option, `fromDrizzle`)](https://pgboss.io/api/adapters)
- [pg-boss, jobs (retries, dead letter, singleton keys)](https://pgboss.io/api/jobs) and [queues (policies)](https://pgboss.io/api/queues)
- [Graphile Worker, `add_job`](https://worker.graphile.org/docs/sql-add-job), [project status](https://worker.graphile.org/docs/project-status) and [performance](https://worker.graphile.org/docs/performance)
- [BullMQ, PostgreSQL backend](https://docs.bullmq.io/guide/postgresql)
- [DBOS Transact for TypeScript](https://github.com/dbos-inc/dbos-transact-ts)
- [Brandur, Transactionally staged job drains in Postgres](https://brandur.org/job-drain)

## Consolidation notes

- New section "Jobs seen from outside": the statuses are `pending`, `running`, `succeeded`, `failed`, `canceled`; `stalled` is a boolean; the identifier is opaque text; a job shown outside has the fields `id`, `status`, `stalled` and `created_at` (coordinator's alignment note); pg-boss's states are mapped to them (R11). This replaces the earlier accepted difference "states follow pg-boss's vocabulary".
- The queue's objects are listed in `contract/schema-exclusions/nest.txt`; the shared rule is ADR-0121 (R1, R6, R20). The reference to ADR-0150 is removed.
- Rule 7: only the required command set exists as commands; job operations belong to the operator API (R10).
- The choice (pg-boss 12 behind the task interface) is unchanged.
- section H: a job shown outside has "at least" the four fields; a surface may add its own, H1.
