# ADR-0190: Operator API contract: a surface of its own under `/api/operator`, uniform reads, named operations

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** API contract
- **Priority:** P1 (three backends implement it; every project's module copies its shape)
- **Related:** spec decisions BKO-D9, BKO-D11, BKO-D13, BKO-D14, and BKO-D31 to BKO-D36. The rules shared with the public API are in ADR-0120 (source of truth and comparison), ADR-0124 (conformance suite) and ADR-0125 (parity policy and dated gaps); this record applies them to the operator API

**What is decided.** The backoffice talks to the backend through HTTP only (ADR-0113), and the backends are interchangeable. This decides the shape of the API it calls: where it lives, how a read looks, how a change looks, and how the contract is kept the same in three implementations. The list of endpoints is in the spec (BKO, "Contracts"); this record fixes the rules every endpoint follows.

## Where operator routes live

| Option | Pros | Cons |
| --- | --- | --- |
| **A surface of its own: every operator route under `/api/operator`, described by its own OpenAPI document, served only by the backoffice assembly (chosen)** | An operator route is recognizable everywhere (a log, a metric, a proxy rule, a test); the public document and the public client contain nothing about operators; the response schemas are written for operators, so a field added for an operator can never reach a customer; the document is one file each backend must match | A second document and a second generated client; an entity read by customers and by operators has two read endpoints |
| Reuse the public routes, with wider rights for an operator (`GET /api/orgs/{id}/items` answers an operator too) | No second endpoint per entity | The public routes are organized by organization and by membership (ADR-0054): an operator is a member of nothing; one schema serves two audiences, so every field must suit both; a mistake in the rights of a public route becomes an operator-level leak |
| One generic endpoint, `POST /api/operator/operations/{name}` and `GET /api/operator/resources/{name}` | The smallest route table; trivial to list | The OpenAPI document no longer types each operation's input and result, so the generated client loses its value; allow-listed filters per resource cannot be expressed |
| GraphQL for the backoffice | Flexible reads, one endpoint | A second API technology in three backends, against a contract entirely made of REST conventions (ADR-0060 to ADR-0069) |

**Justification.** The cost of the chosen option is some duplication: a second read endpoint per entity. It buys the two things an operator API needs most: a response written for operators, and a border that a test can check from outside. The existing conventions (cursor pages, allow-listed sorts, problem details, `ETag`, `Idempotency-Key`) apply unchanged, so a backend implements the operator API with the tools it already has.

## Rules

**The document.**

1. **One document, committed.** `contract/openapi-operator.json`, in the shared folder `contract/` beside the public `contract/openapi.json`, is the contract. As for the public API (ADR-0120), the FastAPI backend generates the committed file in the scaffold and a check keeps it fresh. Every backend generates its own operator document, in OpenAPI 3.1 (the Nest.js backend sets `@nestjs/swagger` to 3.1); none only serves the committed file, because a derived project that keeps another backend must still produce its contract. Two gates in CI, both blocking, after a normalization step: the TypeScript client generated from a backend's document is identical to the one generated from the committed file, and oasdiff reports no difference between the two documents (ADR-0120, rule 6). Operation identifiers are `<resource>_<action>` and schema names are explicit contract names. `packages/operator-api-client` is generated from the committed file. That the three backends' documents give an identical client for this document, extensions included or ignored, is not verified yet: it is proven in the first slice of each backend (ADR-0120), and the risk on the client generator is recorded in ADR-0115. Behavior is checked by the conformance suite (rule 13).
2. **Extensions carry the operator metadata.** Each operation of the document has `x-operator-capability` (the capability it requires, ADR-0117) and, for a change, `x-operator-operation` (its name, and whether it is sensitive, has a preview, may run in bulk). OpenAPI allows such `x-` fields on operations, and the three generators can write them (FastAPI's `openapi_extra`, `@ApiExtension` of `@nestjs/swagger`, `extensions(...)` of utoipa). They are what lets one black-box test check every route (rule 13). The generated client may not carry these fields, so the identical-client gate does not prove they are equal between backends: oasdiff compares them (the normalization keeps `x-operator-*`), and the conformance suite compares each backend's manifest (ADR-0191) with the extensions of the committed document.
3. **Additive changes**, as for the public API (ADR-0082): the backoffice and the backend of one release ship together, so one release of overlap is enough. A change lands on the reference backend first; another backend that does not have it yet declares a dated gap (ADR-0125) and its manifest does not announce it (ADR-0191).

**Reads.**

4. **A resource has a list and a detail.** `GET /api/operator/<resource>` and `GET /api/operator/<resource>/{id}`. Related lists are lists of their own resource with a filter (`GET /api/operator/sessions?account_id=`), not nested trees, so one list component serves them all.
5. **Lists follow ADR-0060 and ADR-0061 without exception:** cursor pages (25 by default, 100 at most), a stable order, a closed list of orderings, one typed parameter per filter, `q` where the resource declares a search, `422` on anything unknown. No total count. No page numbers.
6. **Counts are their own endpoint.** `GET /api/operator/summary` returns the few counts the dashboard shows (failed jobs, emails in failure, accounts being deleted...), each bounded: a count stops at 10,000 and says so.
7. **A detail says what can be done now.** The detail response of a resource carries `available_operations`: the names of the operations this operator can run on this record in its current state (ADR-0191).
8. **A response is an allow-list of fields** written for operators (ADR-0083's rule for errors, applied to reads): never a secret (ADR-0117, rule 5). A generic test scans every response of the document for field names and value shapes of secrets.
9. **Reads of personal data write their access event** (ADR-0117) in the request's transaction. The resource declares it; the list of such resources is in the manifest (ADR-0191).

**Jobs seen from outside the engine.** Each backend has its own queue engine, so the operator API never shows an engine's words. A job's `status` is one of `pending`, `running`, `succeeded`, `failed`, `canceled` (the words of ADR-0052, plus `canceled`, which ADR-0074 already uses). `stalled` is not a status: it is a boolean on a running job whose worker is gone. A job identifier is opaque text (an integer in one engine, a UUID in another). Each backend maps its engine's words to these.

**Operations (every change).**

10. **One operation, one route:** `POST /api/operator/<resource>/{id}/<operation>` for an operation on a record (`POST /api/operator/accounts/{id}/block`), `POST /api/operator/<resource>/<operation>` for one on a collection (`POST /api/operator/operators/invite`). Never `PATCH`, `PUT` or `DELETE` on an operator resource: the verb of the operation is its name.
11. **The request.** A JSON body with `reason` (10 to 500 characters, mandatory) and the operation's own typed fields. `Idempotency-Key` is required (ADR-0068): a retried call never runs twice. `If-Match` is required where the operation edits a value somebody else may have changed (runtime settings, an operator's role) (ADR-0067). `dry_run: true` is accepted by operations that declare a preview: the answer is the plan, and nothing changes; preconditions are checked again at the real call (ADR-0074, point 5).
12. **The answer.** `200` with `operation_id` and the changed resource (or the operation's typed result) when the change is done. `202` with `operation_id` when the work continues in a task: the audit log then holds `*.requested` and later `*.completed` or `*.failed` (ADR-0077). Refusals are problem details (ADR-0083) with these codes:

    | Status | Code | Meaning |
    | --- | --- | --- |
    | `401` | `operator_session_required` | No valid operator session |
    | `403` | `capability_required` | The role lacks the capability |
    | `403` | `step_up_required` | A fresh second-factor proof is needed (ADR-0116) |
    | `404` | `not_found` | No such record |
    | `409` | `operation_not_available` | The record's state does not allow it (already blocked, not failed...), with the state as a parameter |
    | `409` | `last_lead` | The change would leave no `lead` |
    | `422` | the validation codes of ADR-0083 | Invalid input, a missing or short reason |
    | `428` | as ADR-0067 | `If-Match` missing |
    | `429` | as ADR-0085 | Too many operations or exports |
    | `202` | `approval_required` | Reserved for approval by a second operator (ADR-0117); not returned by the scaffold |

13. **Generic tests, from the document.** For every operator route: without a session, `401`; with a role lacking the capability, `403 capability_required`; without `Sec-Fetch-Site: same-origin`, refused (ADR-0114); on the public address, `404`. For every operation: without a reason, `422`; with one, an `ops.*` audit event exists, with the operator, the target and the reason, and is absent when the operation fails; repeated with the same `Idempotency-Key`, one effect. These tests are written once, in the conformance suite (ADR-0124: TypeScript with Vitest, in `conformance/` at the repository root, black-box against each backend's image), as cases named `CONF-OPS-NNN`, and run against each backend. A rule HTTP cannot see is a named case `CASE-OPS-NNN` of `contract/behavior-cases.md`, proven by each backend's own test. The suite needs two helpers from every backend: the command that creates an operator, and `GET /api/operator/audit-events` to read the audit events; on a backend with no operator module yet, the cases that need them are declared gaps until its operator slice. A backend's declared gaps are skipped; an undeclared difference fails.
14. **Same service as the command line.** In each backend the route is thin: it builds the operator context and calls the service function that the command line calls (ADR-0074). An architecture check keeps operator routes from touching the database directly.

**Bulk.**

| Option | Pros | Cons |
| --- | --- | --- |
| **The interface runs the single operation once per selected record, 100 at most, with the same reason and a shared `batch_id` (chosen)** | Nothing more in three backends; each record has its own check, its own audit event and its own result; a failure in the middle is visible per row; the per-operator rate limit bounds it | Not atomic; slow past a hundred records; the browser must stay open |
| A bulk endpoint per operation, taking a list of identifiers | One request; the server bounds and previews | One more endpoint per operation and per backend, with partial-failure rules to define |
| Bulk by filter ("every account matching..."), run as a task | Works on any number | The most dangerous form: needs a preview, a hard cap, a cancel and its own audit; designed for a project that needs it, not built |

Only operations declared `bulk` in the document may be run this way: those safe to repeat and to stop halfway (retry jobs, send failed emails again, replay webhooks, revoke sessions). Blocking, deleting and anything with a notice to a person are single by design. The `batch_id` travels in the body and is stored in the audit event's details, so the audit explorer shows a batch as one group.

**Export.**

15. **CSV by the server.** `POST /api/operator/<resource>/export` for the resources that declare it. It is an operation: capability `<module>.export` (sensitive), a reason, an audit event with the resource, the filters' names and the number of rows. The body carries the same filters and sort as the list. The answer is `text/csv` (RFC 4180, UTF-8, a header line), streamed, with `Content-Disposition: attachment`. At most 10,000 rows; past it the file ends with the limit reached stated in a response header, and the interface says so. Columns are an allow-list per resource. Every cell that begins with `=`, `+`, `-`, `@`, a tab or a carriage return is prefixed with a single quote and quoted, as OWASP advises against formula injection. Larger exports, written by a task to file storage, are designed, not built.

**What is not in the operator API.** No generic write. No query. No download of a stored file's content. No endpoint that returns another party's secret. No bearer-token access: the bearer transport that ADR-0107 (mobile sessions, proposed separately) adds to the public API is never accepted here, in any backend.

## The command line with several backends

| Option | Pros | Cons |
| --- | --- | --- |
| **Each backend keeps a command line in its own language, in process, over the same services; a short required set of commands (chosen)** | Works when the web does not; needs no operator session; creates the first operator; the rule "one service, two entrances" of ADR-0074 holds in each backend | The command line is written per backend |
| One command line for all backends, a client of the operator API | Written once | Useless when the API is down; needs a credential for the operator API, which has no bearer token on purpose; cannot create the first operator |
| The command line dropped, the backoffice only | Less code | No way in during an outage, no bootstrap, nothing for scripts and agents |

The FastAPI backend keeps its full Typer catalog (ADR-0074: jobs, accounts, organizations, webhooks, restore, files, and the rest). The Nest.js and Rust backends need only the required set, whose names, arguments, exit codes and `--json` shape are fixed in `contract/commands.md`: `migrate`, `seed`, the configuration check, diagnostics, create the first operator, reset an operator's access, set maintenance, run a periodic task now, the Argon2 benchmark. Four of these exist for the backoffice: create the first operator, reset an operator's access, set maintenance, diagnostics. For everything else the operator API is the complete operations surface. A rule "a command for each operation of the backoffice", with the full catalog of ADR-0074 in every backend, was considered and is not kept: with a complete backoffice and three backends it would triple the work for commands nobody runs. What remains true is the structural rule: an operation is a service function, and the route and the command, where both exist, are thin.

**Depends on:** ADR-0029, ADR-0045, ADR-0054, ADR-0060, ADR-0061, ADR-0063, ADR-0064, ADR-0067, ADR-0068, ADR-0074, ADR-0077, ADR-0082, ADR-0083, ADR-0085, ADR-0107, ADR-0113, ADR-0114, ADR-0115, ADR-0116, ADR-0117, ADR-0120, ADR-0123, ADR-0124, ADR-0125, ADR-0191.

## Sources

Checked on 2026-12-14.

- [OpenAPI Specification](https://spec.openapis.org/oas/latest.html) (3.2.1; operations and schemas "MAY be extended with Specification Extensions", names beginning with `x-`)
- [FastAPI, advanced path operation configuration](https://fastapi.tiangolo.com/advanced/path-operation-advanced-configuration/) (`openapi_extra`; FastAPI 0.168 emits OpenAPI 3.1.0)
- [NestJS, OpenAPI decorators](https://docs.nestjs.com/openapi/decorators) (`@ApiExtension`; `@nestjs/swagger` 12.1 emits 3.0.0 by default, 3.1 by option)
- [utoipa, `path` attribute](https://docs.rs/utoipa/latest/utoipa/attr.path.html) (`extensions(...)`; utoipa 6.0 emits 3.1.0 by default). Extensions on schemas with utoipa: not verified, and not needed here
- [Hey API changelog](https://raw.githubusercontent.com/hey-api/hey-api/refs/heads/main/packages/openapi-ts/CHANGELOG.md) ("parser: expose OpenAPI extension keywords", 0.89.1), [TanStack Query plugin](https://heyapi.dev/openapi-ts/plugins/tanstack-query), [zod plugin](https://heyapi.dev/openapi-ts/plugins/zod/v4). The exact shape a plugin receives for an extension is not verified; rule 2 does not depend on it, since the interface reads the same metadata from the manifest (ADR-0191)
- [Google AIP-136, custom methods](https://google.aip.dev/136) (operations that are not create, read, update or delete get a verb of their own; address not re-checked on 2026-12-14)
- [RFC 4180, CSV](https://www.rfc-editor.org/rfc/rfc4180.html); [MDN, `Content-Disposition`](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Content-Disposition)
- [OWASP, CSV injection](https://owasp.org/www-community/attacks/CSV_Injection)
- [OWASP Authorization Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html)
