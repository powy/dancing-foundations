# Connection budget

PostgreSQL accepts a fixed number of connections (`max_connections`). A limit per process does not keep the total under it, so this budget is written for the whole deployment (ADR-0010). A project derived from this foundation fills in its own figures with its hosting (ADR-0040).

## Per process

Every distinct pool and dedicated connection is counted once.

| Process | Pool | Connections at most | Default |
| --- | --- | --- | --- |
| API (`python -m app.serve`) | Application pool: `APP_DATABASE_POOL_SIZE` + `APP_DATABASE_MAX_OVERFLOW` | 15 | 10 + 5 |
| Worker (`python -m app.worker`) | Queue pool, the library's default of 4, plus one listening connection (ADR-0211), plus the engine each running job opens for its own database work | 6 | 4 + 1 + 1 |
| Migration step (`alembic upgrade heads`) | One connection, as the owner role | 1 | 1 |

The API enqueues jobs on the session's own connection (ADR-0053), so it adds no queue pool. The worker's start-up checks hold one short-lived connection, closed before the first job, so they add nothing to the worker's peak. Each task body, however, creates an application engine of its own for the run (`create_database_engine`, closed at its end). The worker runs one job at a time (the library's default concurrency of 1) and a job's units of work follow one another, so that engine holds one connection; its pool would allow up to `APP_DATABASE_POOL_SIZE` + `APP_DATABASE_MAX_OVERFLOW`, which a job does not use. A task that opens units of work in parallel, or a higher worker concurrency, raises the figure of 6 by that many connections.

## In total

```
total = API processes × 15 + worker processes × 6 + 1 (migration step, kept as a margin: it ends before the new version starts) + reserve
```

- **Processes** is the highest number that can run at once, including the overlap of old and new instances during a deployment: a rolling deployment of 2 API containers can run 4.
- **One process per container** (ADR-0087 for the API, ADR-0211 for the worker): the number of processes is the number of containers.
- **Reserve**: leave room for administration (`superuser_reserved_connections`, 3 by default, and `reserved_connections` are taken out of `max_connections`, so the application's total must stay under what remains), the backups and a person's console. 5 is a reasonable start.
- The sum stays under `max_connections` with the reserve kept. PostgreSQL's default is 100: 2 API containers and 1 worker, doubled during a deployment, make 2 × 2 × 15 + 2 × 6 + 1 + 5 = 78.

When the total is too high, lower `APP_DATABASE_POOL_SIZE` first (the overflow is only used in bursts), or put a pooler in front of the database (ADR-0010: test the prepared statements through it).

## The migration step

Migrations never run in the application or the worker. They run as a separate step before the new version starts, one runner per database (ADR-0075, rule 8): `alembic upgrade heads` in the image, with `APP_MIGRATION_DATABASE_URL` (the owner role) and `APP_DATABASE_APPLICATION_ROLE`. If it fails, the deployment stops and the old version keeps running. The API and the worker, which hold the application role only, refuse to start on a database that is behind the code (ADR-0080). `infra/e2e/docker-compose.yml` shows the order: the `migrate` service completes before `api` and `worker` start.
