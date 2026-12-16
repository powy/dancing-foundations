# Behavior cases

The rules a document cannot express (ADR-0124 rule 5, spec [CTR](../docs/specs/CTR-backend-neutral-contract.md), CTR-R11). Each has an identifier that is never renumbered, never reused, and never moved to another area:

- A `CONF-<AREA>-NNN` identifier: the conformance suite proves it, black-box, against every backend. The suite's test title starts with the identifier.
- A `CASE-<AREA>-NNN` identifier: HTTP cannot see it, so each backend proves it with a test of its own that carries the identifier (in the FastAPI backend, `@pytest.mark.req("CASE-…")`). A `CASE-` line also says why it cannot be black-box.

The areas are the closed list of ADR-0124 (rule 5): `AUTH`, `SESSION`, `ORG`, `ITEMS`, `FILES`, `ERR`, `LIST`, `CONC`, `STATIC`, `EMAIL`, `MOBILE`, `OPS`, `PRIV`, `CONFIG`, `PROC`, `JOBS`, `TXN`, `DB`, `HOOKS`. `mise run lint` refuses an identifier with another area, a repeated one, and a line of the lists below that has none.

A line is `` - `<identifier>`: <the guarantee, in one sentence>. Source: <the record or the proof>. `` and, for a `CASE-`, ` Not black-box: <why>.` The guarantee is about behavior; a value that is private to a backend (the content of a cursor, an `ETag`, the fingerprint of an idempotent request, the rate-limit key) is never part of one.

This file grows with every slice that builds something observable. What it covers so far is background work and transactions; the other parts of CTR-R11 arrive with the slice that builds them.

## Background work

- `CASE-JOBS-001`: A job enqueued inside a transaction that rolls back is not written: no job exists afterwards, and the business rows of that transaction are gone with it. Source: ADR-0053, ADR-0052. Not black-box: the suite never reads the database (CTR-D15) and the job queue has no public route.
- `CASE-JOBS-002`: A job enqueued inside a transaction that commits is written exactly once, together with the business rows, and no other connection sees either before the commit. Source: ADR-0053. Not black-box: the same reason as `CASE-JOBS-001`.
- `CASE-JOBS-003`: A job whose worker was killed while running it is run again by another worker and finishes, within a bounded number of attempts. Source: ADR-0052, ADR-0080. Not black-box: it needs a worker killed in the middle of a job, and the worker is not an address the suite receives.
- `CASE-JOBS-004`: Every status of the job engine maps to one of `pending`, `running`, `succeeded`, `failed`, `canceled`, and `stalled` is a boolean that is true only on a running job. Source: ADR-0123 point 3, CTR-R22. Not black-box: no route or command shows a job yet; the rule is a function of the backend, proved where the engine's own words are known.

## Transactions

- `CASE-TXN-001`: When the database refuses a commit after the route wrote, the client gets an error response (a problem document with status `500` and the code `internal_error`), never a success; nothing the transaction wrote remains; and no text of the database's message or of the submitted values is in the response. Source: ADR-0083, ADR-0091 rule 3. Not black-box: it needs a constraint checked at the commit that no public route can trigger.
- `CASE-TXN-002`: No database transaction is open while a job or a request waits on a call to an external service. Source: ADR-0009, ADR-0065. Not black-box: it is seen from the database's own list of sessions, which the suite never opens.

## Jobs shown outside the engine

Wherever a job is shown outside the engine (a command's output, later a route), it has at least these fields:

| Field | Type | Meaning |
| --- | --- | --- |
| `id` | text | Opaque: a reader never parses it or compares it by order. |
| `status` | text | One of `pending`, `running`, `succeeded`, `failed`, `canceled`. |
| `stalled` | boolean | True only on a `running` job whose worker has stopped; always false on any other status. |
| `created_at` | text | RFC 3339 in UTC with six fractional digits. |

A surface may add fields of its own (the operator API does). The mapping from the engine's words to these statuses is one function in each backend, with a test (`CASE-JOBS-004`). `stalled` is not a status.
