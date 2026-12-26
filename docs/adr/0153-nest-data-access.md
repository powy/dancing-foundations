# ADR-0153: Data access in the Nest.js backend: Drizzle ORM on node-postgres, with an explicit unit of work

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Backend
- **Related:** spec decisions NEST-D7, NEST-D15, NEST-D16. The TypeScript counterpart of ADR-0008 (SQLAlchemy), ADR-0009 (access mode and unit of work) and ADR-0010 (driver)

**What is decided.** How the Nest.js backend talks to PostgreSQL: the library that builds queries and types rows, the driver under it, and how transactions are opened and passed. Migrations are in ADR-0154.

**What the base requires of it** (none of this depends on Python):

- a transaction is a visible block that commits before the response; the handle is passed to whatever must write in it, the job queue included (ADR-0009, ADR-0053, ADR-0072);
- locking reads (`FOR SHARE` on the membership, `FOR UPDATE` on a parent row), atomic statements with `RETURNING`, and plain SQL when needed (ADR-0069, ADR-0085);
- no implicit loading and no hidden write: what a function reads and writes is in its code (ADR-0009, ADR-0047);
- composite foreign keys, partial indexes and check constraints describable in the table definitions (ADR-0044);
- instants read and written with microseconds (ADR-0063), which a JavaScript `Date` cannot hold (ADR-0159);
- table definitions separate from API schemas (ADR-0008).

Versions and weekly downloads (week of 6 to 12 December 2026) were read on 2026-12-14.

| Option | Pros | Cons |
| --- | --- | --- |
| **Drizzle ORM, its SQL-like query builder, on `pg` (chosen)** | Tables defined in TypeScript, rows typed from them, queries that read like the SQL they produce, with `for("share")`, `onConflictDoUpdate`, `returning` and a `sql` escape; a transaction is `db.transaction(async (tx) => …)` and `tx` is an ordinary value to pass; no identity map, no lazy loading, no flush; column types are configurable, so an instant can be a `Temporal.Instant` (ADR-0159); pg-boss ships a `fromDrizzle` adapter for enqueueing in that transaction (ADR-0157); the most downloaded data library for TypeScript (54 million a week), its team employed by PlanetScale since March 2026 | Still before 1.0: stable is 0.45.4, and 1.0 is at its sixth release candidate with breaking changes (the relational query API, the migration folder layout); its migration tool is forward-only (ADR-0154 does not use it to run migrations) |
| Prisma | The best known ORM in TypeScript job offers; a schema file, a generated client, a polished workflow | In the middle of a rewrite: `npm install prisma` installs the release candidate of version 8, with a different API and no generated client, while the client package is still 7; no locking reads in its query API (raw SQL only); its introspection does not represent check constraints, expression indexes or deferred constraints; timestamps come back as JavaScript `Date` values, which hold milliseconds (not re-verified for version 8) |
| Kysely, with types generated from the database (`kysely-codegen`) | A typed SQL builder and nothing else; the database is the only definition of the schema, so no drift is possible; 33 million downloads a week; pg-boss has a `fromKysely` adapter | Also before 1.0 (0.29.9); no table definitions in code, so no equivalent of the models the base reviews and checks against migrations; fewer job offers name it. The closest alternative, and the one to take if Drizzle's 1.0 goes badly |
| TypeORM 1.1 | What NestJS's documentation shows (`@nestjs/typeorm`) and what most older NestJS codebases use; 1.0 released in May 2026 by a new team | Entities are decorated classes with optional lazy relations and an entity manager that tracks them: the implicit behavior ADR-0009 forbids; several years of slow maintenance before the new team |
| MikroORM 7 | A true unit of work and identity map, the closest to SQLAlchemy's session | Changes are flushed implicitly from tracked objects: rule "decide, then write" (ADR-0091) becomes hard to read in the code; 1.8 million downloads a week |
| SQL by hand on `pg` | Full control | Row types and mapping maintained by hand |

**Justification.** The base chose SQLAlchemy for explicit control and then wrote rules to switch off its implicit parts (`lazy="raise"`, `expire_on_commit=False`). Drizzle starts where those rules end: it has no implicit part. It is also where the criteria meet: the most used (employability), the current direction of the ecosystem (dynamism), and thin enough to replace (flexibility), since queries are close to SQL and live in services and repositories, not spread through entities. Prisma would be the popular answer in a normal year; choosing a library during its rewrite, for a foundation meant to last, is the wrong moment, and two of its limits touch the contract directly.

**Rules.**

1. **The builder, not the relational query API.** Queries use `select`, `insert`, `update`, `delete` and `sql`. The relational query API (`db.query.…`) is not used: it is the part 1.0 replaces. Joins are written.
2. **Exact pin, and a planned move to 1.0.** The version is pinned exactly (ADR-0035) and never updated automatically across a minor version before 1.0 (ADR-0038). The move to 1.0 is one pull request once it is stable.
3. **Table definitions.** Each feature owns its tables in `<feature>.tables.ts`; `src/db/schema.ts` imports them all (the assembly exception of ADR-0003). Only the registry and the drift check import another feature's tables. A feature's public functions return plain typed values, never query builders.
4. **The unit of work is the only way to a transaction** (ADR-0009). `core/` exports one helper; no code outside `core/` can reach the pool.

   ```ts
   const item = await this.unitOfWork.forMember(organization, async (tx) => {
     // session and membership re-checked here, membership row locked FOR SHARE
     const created = await insertItem(tx, organization, input, now);
     await this.tasks.enqueue(tx, indexItem, { item_id: created.id });
     return created;
   }); // committed here, before the controller builds the response
   ```

   - The callback's end commits; an error thrown inside rolls back. A failed commit reaches the client as an error.
   - Three forms, as in the base: for a signed-in member (re-checks session and membership in the transaction, with the shared lock), for a signed-in account without organization, and for work with no account (tasks completing a committed intent, commands with an operator context).
   - The guards that authenticate and resolve the organization use their own short block, closed before the handler runs (the check at the edge).
   - A request that calls an external service uses two blocks. The helper opens the transaction span of ADR-0050, and the test "no transaction span is open during the external call" is written with the helper, before any feature.
5. **`tx` is a typed argument.** Every function that reads or writes takes it explicitly. Nothing carries it in `AsyncLocalStorage` (ADR-0158, rule 8).
6. **Constraint violations are translated once.** `pg` reports the constraint's name and the SQLSTATE; one mapper in `core/` turns a known unique violation into the declared `409`, a known foreign key on a client-supplied reference into `422`, and anything else into a server error (ADR-0069).

## The driver

| Option | Pros | Cons |
| --- | --- | --- |
| **`pg` (node-postgres) 8 (chosen)** | The reference driver: 115 million downloads a week; the one pg-boss, Graphile Worker and Kysely's core dialect use, so the queue and the application share a driver, as psycopg does in the base (ADR-0010); its own pool with the settings ADR-0009 asks for; type parsers configurable per PostgreSQL type; the OpenTelemetry instrumentation targets it | Callbacks-era API under the promises; slower than postgres.js in benchmarks |
| `postgres` (postgres.js) 4 | Fast, pleasant tagged-template API | Version 4 (29 October 2026) is a rewrite with breaking changes, six weeks old; pg-boss does not use it, so two drivers and two pools |

- **Pool settings are explicit:** maximum size, the time a request may wait for a connection (the equivalent of `pool_timeout`), idle timeout. Every connection sets the time zone to UTC, a `statement_timeout` and an `idle_in_transaction_session_timeout`.
- **Prepared statements.** `pg` sends unnamed statements unless a name is given, and the code gives none, so a pooler in transaction mode needs no special setting. Verified against the real pooler when a project has one (ADR-0010).
- **Connection budget.** The API holds one pool. The worker holds the application pool and pg-boss's own. Counted per process and in total, as ADR-0010 says.

**Discussion.**

- **The event loop.** Node runs application code on one thread, as asyncio does: the rules of ADR-0009 apply as written (no external I/O inside a transaction, CPU work to a worker thread or the job queue). Nothing here blocks: `pg` and Drizzle are fully asynchronous.
- **Models and migrations.** Table definitions are the counterpart of SQLAlchemy models; a test fails when they and the migrated database disagree (ADR-0154), the counterpart of `alembic check`.
- **Reversibility.** Moving from Drizzle to Kysely changes the query code of services and the table definitions; the unit of work, the transaction handle's role, the migrations and the driver stay. It is a refactor per feature, not a redesign.

**Depends on:** ADR-0003, ADR-0008, ADR-0009, ADR-0010, ADR-0044, ADR-0047, ADR-0050, ADR-0063, ADR-0069, ADR-0072, ADR-0151, ADR-0154, ADR-0157, ADR-0158, ADR-0159.

## Sources

- [Drizzle ORM releases](https://github.com/drizzle-team/drizzle-orm/releases) and [changes from 0.x to 1.0](https://orm.drizzle.team/docs/v0-v1-changes)
- [Drizzle joins PlanetScale](https://planetscale.com/blog/drizzle-joins-planetscale)
- [Drizzle, transactions](https://orm.drizzle.team/docs/transactions) and [select (`for`)](https://orm.drizzle.team/docs/select)
- [Prisma, release status](https://www.prisma.io/docs/orm/release-status?view=full) and [coming from Prisma ORM 7](https://www.prisma.io/docs/orm/coming-from-prisma-orm-7)
- [Prisma 7, introspection limits](https://www.prisma.io/docs/orm/v7/prisma-schema/introspection)
- [Kysely, dialects](https://kysely.dev/docs/dialects)
- [TypeORM 1.0](https://typeorm.io/blog/typeorm-1-0)
- [MikroORM, unit of work](https://mikro-orm.io/docs/unit-of-work)
- [node-postgres](https://node-postgres.com/)
- [postgres.js releases](https://github.com/porsager/postgres/releases)
- [pg-boss, adapters (`fromDrizzle`, `fromKysely`)](https://pgboss.io/api/adapters)
- [npm download counts API](https://api.npmjs.org/downloads/point/last-week/drizzle-orm)
