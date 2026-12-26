# Implementation check list

Points that are decided, and easy to get wrong in code. Nothing here is a new requirement: each cites its decision. Read the part that matches the work in hand.

## Database and transactions

- [ ] **UTC on every connection** (ADR-0063): set the PostgreSQL time zone in the connection options.
- [ ] **Decimals as strings** (ADR-0063): response models emit `"12.30"`, with a test of the format.
- [ ] **Conditional state changes** (ADR-0059, ADR-0069): `UPDATE … WHERE id = … AND state = 'pending'`, then check the row count.
- [ ] **Test helpers that destroy** (ADR-0031): the clone and drop helper ends sessions and drops databases with `FORCE`. It refuses any server other than the configured disposable test server, and any name it did not create. The template cache key covers the package's and the queue's migrations, not only the application's.
- [ ] **Stalled and finished jobs** (ADR-0080, ADR-0079): the stalled-job retry is periodic with a queueing lock; a task whose last attempt ends a row or writes an event also declares `give_up`, for a worker that dies during that attempt, and `no_retry_reason` when a failed job run again would do nothing (ADR-0219); the removal of old jobs also covers failed, canceled and aborted ones.

## HTTP and frontend

- [ ] **CSRF header in one place** (ADR-0018, ADR-0029): one interceptor of the generated client adds it to every unsafe request. A hand-written `fetch` would lack it.
- [ ] **Cache keys** (ADR-0024): the organization is in every query key; requests in flight are canceled and private caches cleared at sign-out.
- [ ] **Fallback to `index.html`** (ADR-0082): never under `/api/`, `/healthz` or `/readyz`.
- [ ] **A route comes with its `CONF-` cases** (ADR-0124, CTR-R31): a route added or changed adds or changes its cases in `conformance/` and their lines in `contract/behavior-cases.md` in the same pull request; a behavior seen from outside is proved there, not again in `backend/tests/`. A case HTTP cannot see is a `CASE-` with its own test.
- [ ] **OpenAPI without a server** (ADR-0029): generate the schema by importing the application, with a stable key order, without a database or production settings. The start-up checks of ADR-0080 do not run at import.
- [ ] **Paraglide before `tsc`** (ADR-0076): type checks, tests, lint and the pre-push hook compile the messages first, since the output is not committed.

## Instrumentation and lifecycle

- [ ] **Async engine** (ADR-0050): instrument through the engine's synchronous facade (verify on the pinned version). Initialize the SDK once per worker process, not at import.
- [ ] **Transaction span** (ADR-0050): one test asserts that an HTTP call made inside the unit of work appears as its child.
- [ ] **Exec form** (ADR-0080): no shell wrapper without `exec` in the container.

## Tooling

- [ ] **Import Linter and facades** (ADR-0003): forbidden contracts check indirect imports by default. When a feature reaches `files` through `platform.files.api`, allow the facade and keep the internals forbidden.
- [ ] **Renovate** (ADR-0038): Procrastinate, the OpenTelemetry instrumentation packages and the API client generator stay out of automatic merging, since each can need a manual step.
- [ ] **CI minutes** (ADR-0037, ADR-0043): a private repository has a limited quota, and the merge queue runs the suite a second time.

## For a derived project, not for the foundation

- **Company sign-in** (ADR-0070, ADR-0071): an organization that requires its identity provider checks how the session was authenticated on each access, or a linked password bypasses the provider. One organization's policy does not disable email recovery for an account that belongs to several.
- **Recurring local times** (ADR-0063): define what happens at the daylight-saving gap and overlap.
