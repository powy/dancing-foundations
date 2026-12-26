# NEST: Nest.js backend

Scope: backend-nest
Status: draft

Written on 2026-12-14. Versions and maintenance facts were checked online that day; what could not be checked is said in the record or decision concerned. Consolidated the same day with the rulings R1 to R51 of `RECONCILIATION.md`, a file that is not in the repository; each change is listed in *Decisions*, "Changed by consolidation".

Records ADR-0151 to ADR-0159 (in `../adr/`) are specific to this backend. The rules shared by every backend are in ADR-0120 (API contract: source of truth and comparison), ADR-0121 (schema and migrations), ADR-0122 (authentication), ADR-0123 (layout, process interface and CI), ADR-0124 (conformance suite) and ADR-0125 (what "compatible" means, parity policy and dated gaps). Numbers 0150 and 0160 are not used: their content is in 0120, 0124 and 0125.

## Goal

A second backend for the foundation, written in TypeScript on NestJS, that a project can pick **instead of** the FastAPI backend. "Compatible" means interchangeable:

- the same HTTP API contract, so the web application, the mobile application and the backoffice run against it unchanged, with the same generated clients;
- the same PostgreSQL contract schema (tables, constraints, functions, roles and privileges), and the same formats for what is stored in it;
- the same behavior guarantees: every proof of the base's stages holds, by the same black-box tests where a test can see it, by an equivalent test of its own where it cannot.

A project started from the foundation picks one backend and deletes the others.

The reference backend (FastAPI) never waits for this one. What the Nest.js backend does not do yet is a *dated gap*: a line in `backend-nest/conformance-gaps.toml` with the case or operation, a reason and an end date (ADR-0125). The target stays full parity; a backend with gaps past their end date is not offered to new projects.

## Non-goals

- Running two backends on one database at the same time, or switching backend on a live database. The stored formats make a switch possible for the contract schema; it is not a supported or tested feature, and the job engine's tables are never portable (ADR-0121).
- Sharing code between the Nest.js backend and the applications beyond what the contract generates (NEST-D37).
- The same job-queue tables, the same telemetry attribute names, the same email layout or the same human-readable command output as FastAPI. Each is a documented difference (see *Parity*).
- The full command catalog of ADR-0074. Only the required set of `contract/commands.md` is built; the operator API is the complete operations surface.
- Features the base does not have. This backend follows the base; it never precedes it.
- Bun or Deno support, GraphQL, WebSockets, microservices transports of NestJS.
- Hosting choices (ADR-0040).

## Requirements

Contract and parity

- NEST-R1: The backend generates its OpenAPI documents from code, in OpenAPI 3.1 (`@nestjs/swagger` set to 3.1): the public one and the operator one. After the shared normalization step they describe the same API as `contract/openapi.json` and `contract/openapi-operator.json` (routes, parameters, schemas, statuses, enumerations, declared problem codes, operation and component names). The proof is NEST-R2: two blocking gates, the identical generated client and no oasdiff difference.
- NEST-R2: Two CI gates, both blocking, after the shared normalization: the TypeScript client generated from the Nest.js document is byte-identical to the one generated from the committed file (`packages/api-client`), and oasdiff reports no difference between the two documents; the same holds for the operator document and `packages/operator-api-client`. An operation declared as a gap is left out on both sides before the comparison (NEST-D47).
- NEST-R3: The conformance suite (ADR-0124) passes against the Nest.js production image, including its authentication folder, except the cases declared in `backend-nest/conformance-gaps.toml`. An undeclared difference or a gap past its end date fails the run.
- NEST-R4: A database migrated by the Nest.js series has a contract schema identical to `contract/schema.sql` (the normalized `pg_dump --schema-only` snapshot of ADR-0121), privileges of the application role included. Only the objects listed in `contract/schema-exclusions/nest.txt` are outside the comparison: pg-boss's objects and dbmate's two bookkeeping tables.
- NEST-R5: Durable stored values use the formats of `contract/stored-formats.md`, proven with the vectors of `contract/auth-vectors.json`: argon2id PHC strings with the configured parameters, SHA-256 of session and link tokens, the same status values and audit action codes, and (with NEST-S9) the protection of an operator's TOTP secret and the recovery codes.
- NEST-R6: Every `CASE-` case of `contract/behavior-cases.md` (a rule HTTP cannot see) names a test of this backend, with the identifier as the prefix of the test's name; a check fails on a case with neither a test nor a declared gap.
- NEST-R7: The backend reads the environment variables of `contract/settings.md` with the same names, types and defaults, and exposes the required command set of `contract/commands.md`, under the executable name every image shares, with the same names, arguments, exit codes and `--json` output.
- NEST-R8: The Playwright end-to-end suite runs unchanged against the Nest.js image behind the HTTPS proxy: one smoke journey (sign up, sign in, one item; one operator sign-in once NEST-S9 exists) in the merge queue; the full suite in the three browsers every night, reported, non-blocking.

API conventions (ADR-0060 to ADR-0069, ADR-0083, ADR-0111)

- NEST-R9: Every error the application produces is an RFC 9457 problem with `Content-Type: application/problem+json`, a code from the shared registry and only the parameters that code allows; no submitted value, message of a library, SQL or stack trace is ever copied into a response. Unknown routes under `/api`, unsupported methods (`405` with `Allow`), oversized bodies (`413`) and malformed JSON follow the same format. A body with a shape error (wrong JSON type, missing required field, unknown field, malformed JSON) lists at least one entry in `errors`; a well-shaped body that breaks constraints lists every violated constraint (`contract/behavior-cases.md`).
- NEST-R10: Instants are written in UTC with `Z` and exactly six fractional digits whatever the database session's time zone; an instant without offset is refused; dates are `YYYY-MM-DD`; decimals and integers beyond 2^53 are strings.
- NEST-R11: Field names are snake_case on the wire; unknown request fields and query parameters are refused with `422`.
- NEST-R12: Lists use cursor pagination with a stable order, a bounded page size and a cursor bound to endpoint, organization, ordering and filters; every declared ordering uses an index.
- NEST-R13: `PATCH` follows JSON Merge Patch: absent unchanged, `null` clears or is refused on a required field, nested objects merged, the whole result validated.
- NEST-R14: `ETag`, `If-Match`, `412` and `428` as in ADR-0067, with the weak form accepted and a read-only `version` field.
- NEST-R15: `Idempotency-Key` as in ADR-0068: bound to account, method, route and body; inserted in the business transaction; permission checked before a stored response is returned; never a stored `Set-Cookie`.
- NEST-R16: A constraint violation becomes the declared `409` or `422`, never a raw database error (ADR-0069); rules spanning several rows lock the parent row first.
- NEST-R17: Once ADR-0111 is built on the reference: the `App-Platform` and `App-Version` gate, `403 app_update_required` (except on `GET /api/config` and sign-out), the `mobile` version fields of `GET /api/config`, and the start-up refusal of a minimum version above the latest.

Transactions and background work

- NEST-R18: A transaction exists only inside a unit-of-work block, which commits before the response is sent; a failing commit gives the client an error.
- NEST-R19: No transaction is open during an external call; a signed-in request re-checks session and membership inside each block, with a shared lock on the membership row.
- NEST-R20: A task is enqueued on the business transaction: rollback leaves no job, commit leaves exactly one, nothing is visible before the commit. `enqueue` cannot be called without the transaction handle.
- NEST-R21: Tasks run at least once, with bounded retries and a final failed state; a killed worker's job runs again; arguments are identifiers only, parsed when the task runs; each task declares its kind (ADR-0052).
- NEST-R22: Every email goes through the outbox, written in the business transaction and sent by the worker; its content is cleared once sent.

Authentication and organizations

- NEST-R23: The authentication package `packages/auth-nest` owns the tables and routes of ADR-0072, never commits, never sends an email itself, and is consumed as a built package by an isolated consumer application (ADR-0073).
- NEST-R24: Sessions, CSRF, password hashing, the identity lifecycle, OIDC and rate limiting behave as ADR-0017 to ADR-0019, ADR-0070, ADR-0071 and ADR-0085 state, by the shared specification of ADR-0122; once built on the reference, the mobile additions of ADR-0107 (bearer issuance and transport, lifetimes per transport, the CSRF rule without `Origin`, `sessions.client_name`, the provider exchange; NEST-S8). Operators are not accounts: sessions have no audience, and operator sign-in is NEST-R33.
- NEST-R25: Every route under `/api/orgs/{organization_id}` goes through one guard returning an immutable `OrganizationContext`; a non-member receives the same `404` as for an organization that does not exist; one function `can()` decides permissions.
- NEST-R26: Organization-owned tables follow ADR-0044 (composite foreign keys); the database refuses a cross-organization reference.

Files, external services, operations

- NEST-R27: Files go through a `FileStorage` interface with `local` and `s3` implementations passing one contract test suite; uploads follow the two-step protocol, the API mode cutting an oversized upload mid-stream; published bytes are immutable; states `pending`, `ready`, `deleting` with their three tasks.
- NEST-R28: Each external service has one adapter with a shared client, explicit connect and read timeouts, a total deadline, bounded retries with jitter and a concurrency limit; errors are translated at the boundary.
- NEST-R29: Webhooks are verified on the raw body, stored, deduplicated and processed by a task; a provider's route answers `404` without its secret.
- NEST-R30: The operations command line calls the same services with an explicit operator context, writes its audit record in the same transaction, and offers the required set of `contract/commands.md` (`migrate`, `seed`, configuration check, diagnostics, `operators create` for the first operator, `operators reset` for an operator's access, set maintenance, run a periodic task now, Argon2 benchmark), not the full catalog of ADR-0074. Each operation is one service function, called by the command and by the operator route.
- NEST-R31: `audit_events`, the retention registry and the purge tasks behave as ADR-0077, ADR-0079 and ADR-0081; the application role can neither update nor delete a log line.
- NEST-R32: The API, the backoffice, the worker and the command line refuse to start on a database that is behind, on another project's database, and on unsafe production configuration; `/healthz` and `/readyz` behave as ADR-0080; on `SIGTERM`, readiness fails before connections are refused and requests in progress complete.
- NEST-R33: Once ADR-0113 to ADR-0119, ADR-0190 and ADR-0191 are built on the reference: a second entry point serves, on its own host names, only the operator API under `/api/operator`, the health addresses and the backoffice's files; the public application mounts no operator route. An operator is a separate identity, never an account (ADR-0116): its own tables (`operators`, `operator_credentials`, `operator_factors`, `operator_sessions`, `operator_invitations`), its own sign-in module with a second factor, the cookie `__Host-operator-session`, never a bearer token, no session audience and no grant on an account. The backend generates the operator document (NEST-R1, NEST-R2), and `GET /api/operator/manifest` announces exactly the modules it has (ADR-0191). The minimum is sign-in, operators, accounts and health; a missing module is a declared gap.

Cross-cutting

- NEST-R34: Traces, metrics and JSON logs as ADR-0050: export off without an endpoint, `request_id`, `trace_id` and `span_id` on every log line, a transaction span from the unit of work, route templates in spans, no secret or personal data in a log or a span.
- NEST-R35: Release flags as ADR-0089: one typed list, off by default, `404` at the edge, every flag on in tests, `FLAG-CLEANUP` comments checked.
- NEST-R36: The production image serves the built web application under the caching, routing and security-header rules of ADR-0082, and `GET /api/config` from an explicit typed list.
- NEST-R37: Code follows the three levels of ADR-0003 and the style of ADR-0047 and ADR-0091 as ADR-0158 applies them; dependency-cruiser enforces the boundaries.
- NEST-R38: Every test gets its own database cloned from a migrated template, with the real roles (ADR-0031, ADR-0081).

## Constraints

- The base's records stay in force; where this spec is silent, the base's rule applies as written.
- The shared working assumptions: backends are interchangeable; the API contract is the meeting point; one PostgreSQL schema. Folder: `backend-nest/`; package: `packages/auth-nest/`.
- PostgreSQL at the project's version (at least 18, ADR-0007). Node.js 26, pinned in `mise.toml`.
- One pnpm workspace (ADR-0102): `backend-nest` and `packages/auth-nest` are members, listed by name. One pnpm version for the whole workspace, pinned once (12 if the check run in MOB-S3 passes, otherwise 11). ADR-0102 carries this backend's needs: a named catalog entry for TypeScript (this backend may stay on TypeScript 6), which is the single allowed exception to ADR-0102's one-version rule; `zod` 4 in the catalog; one allow-list for dependency build scripts. To verify in the first workspace slice: that pnpm's strict catalog mode accepts named catalogs.
- Folder names: `backend/`, `backend-nest/`, `backend-rust/`, `frontend/`, `mobile/`, `backoffice/`, `packages/`, `contract/`, `conformance/`, `e2e/`. The contract files have one set of names for every backend (ruling R1, ADR-0120: `contract/openapi.json`, `contract/openapi-operator.json`, `contract/problem-codes.json`, `contract/behavior-cases.md`, `contract/stored-formats.md`, `contract/auth-vectors.json`, `contract/schema.sql`, `contract/schema-exclusions/nest.txt`, `contract/settings.md`, `contract/commands.md`, `contract/conformance.env`, `contract/emails/`).
- No new service: PostgreSQL remains the only one; no Redis.
- Vocabulary of ADR-0090: *account*, never *user*; US English. Wire and database names are snake_case; TypeScript variables and functions are camelCase; properties of API data and of table rows are snake_case (ADR-0064).
- Dependencies' licenses within ADR-0094's list; the npm additions arrive with this backend's first lockfile, as dated amendments (NEST-Q9).
- Case identifiers are never renumbered: `CONF-<AREA>-NNN` for a case of the conformance suite, `CASE-<AREA>-NNN` for a case of `contract/behavior-cases.md` that HTTP cannot see.

## Parity: where it is hard, and what is recommended

| # | Point | Difficulty | Recommendation |
| --- | --- | --- | --- |
| 1 | OpenAPI 3.0 from `@nestjs/swagger`, 3.1 from FastAPI | The same schema is written differently (nullable, examples) | **Parity.** `@nestjs/swagger` is set to 3.1; one normalization step runs on both documents (canonical form of nullable fields; descriptions, summaries, titles and examples removed; `x-operator-*` extensions kept); two blocking gates: the identical generated client, and no oasdiff difference (ADR-0120, ADR-0155) |
| 2 | Field validation errors | Pydantic and zod report different codes, counts and orders for one invalid body | **Parity on what the contract promises** (`contract/behavior-cases.md`): a shape error gives at least one entry in `errors`; a well-shaped body lists every violated constraint, compared as a set; codes are named by constraint, not by a validator's error type (ADR-0155). Matching Pydantic's full list for a shape error is not required, which removes the costliest part |
| 3 | Microsecond instants | `Date` and `pg`'s defaults lose three digits silently | **Parity,** through `Temporal` (ADR-0159) |
| 4 | Migrations: a down part, one transaction per migration | The usual Node tools are forward-only | **Parity,** through SQL files and dbmate, at the price of hand-written SQL (ADR-0154) |
| 5 | `405` with `Allow`, `413`, malformed JSON, unknown `/api` routes | Express answers `404` for a wrong method, and its parser errors are its own | **Parity.** One fallback handler computes the allowed methods; parser errors are mapped to problems. The codes for malformed JSON (`400`), unsupported media type and unknown query parameter are in `contract/problem-codes.json` |
| 6 | Job queue | Another engine, other tables, other state names | **Documented difference** on the engine and its tables, which are private (`contract/schema-exclusions/nest.txt`). **Parity** on what is shown outside the engine: the statuses `pending`, `running`, `succeeded`, `failed`, `canceled`, `stalled` as a boolean on a running job, an opaque text identifier (ADR-0157) |
| 7 | Native Google Cloud Storage and Azure backends | obstore gives them to FastAPI; the AWS SDK speaks S3 only | **Documented difference.** `local` and `s3` shipped; Google through its S3 interoperability mode or an adapter a project adds |
| 8 | Email templates and wording | Jinja2 on one side, React Email on the other | **Parity** on texts: every backend reads the shared `.po` catalogs of `contract/emails/`. **Documented difference** on layout. The suite checks, per email, the recipient, the language, the subject and the exact form of the link |
| 9 | Telemetry | Different instrumentations name spans and attributes differently | **Documented difference** on names. **Parity** on what must exist: the transaction span, one span per query, route templates, the three identifiers in logs |
| 10 | Log lines | pino's default keys and levels differ from Python's | **Parity on the required keys** (`timestamp`, `level` as a word, `message`, `request_id`, `trace_id`, `span_id`), set by pino formatters; other keys free. They are part of the process interface (ADR-0123) |
| 11 | Password hashing budget | A thread pool instead of a thread per hash | **Same guarantee, other mechanism** (ADR-0156, point 6) |
| 12 | Command output | Typer and commander format help and tables differently | **Parity** on names, arguments, exit codes and `--json`, for the required set of `contract/commands.md` only; human text free. The full catalog of ADR-0074 is not mirrored |
| 13 | Shutdown | Easier than with uvicorn: the application owns the server | **Parity,** same test: the shutdown case of `conformance/process/` (ADR-0124, ADR-0152) |
| 14 | Response headers of a framework | `Content-Type` with or without `charset`, `X-Powered-By`, ETag generation of Express | **Parity** on what the contract names; Express's automatic `ETag` and `X-Powered-By` are switched off; the suite compares media types, not the parameter |
| 15 | Cursor content, ETag values, idempotency fingerprints, rate-limit keys | Internal encodings | **Not contract.** They are private to a backend; each is always replayed to the backend that issued it |
| 16 | Following the reference in time | Every contract change would otherwise need TypeScript work in the same pull request | **Dated gaps.** The reference never waits; what is missing here is declared in `backend-nest/conformance-gaps.toml` with an end date, and shown in `docs/backends.md` (ADR-0125) |

## Open questions

| ID | Question | Default assumption | If wrong | Answer | Why |
|---|---|---|---|---|---|
| NEST-Q1 | When is this backend built, relative to the base's stages? | Once the example feature (`items`) and the mobile session routes (ADR-0107) exist on the FastAPI backend. The contract preparation (the `contract/` files, the first conformance cases) is done during the base's first steps. Rust follows Nest.js. Mobile and backoffice routes are this backend's last slices, declared gaps until then | Starting earlier means reworking both when the contract moves | | |
| NEST-Q2 | Must every contract change be green on every backend in the same pull request? | No. The reference never waits: this backend declares dated gaps in `backend-nest/conformance-gaps.toml`; its conformance run skips them and fails on an undeclared difference or an expired date (ADR-0125) | Strict parity: every pull request that changes the contract also carries the Nest.js work, so the base is slowed by this backend, and no gap file exists | | |
| NEST-Q3 | Does the foundation keep all backends on `main`, or does each live on a long branch or in its own repository? | All on `main`, in their folders, with CI selecting jobs by path | Separate repositories need the contract published as a package, and the drift ADR-0001 refused returns | | |
| NEST-Q4 | Per-backend migrations with a parity check, or one shared SQL set? | Per backend (ADR-0121; the Nest.js tool is ADR-0154) | The Nest.js series is already plain SQL: it would become the shared set with little change; the work is on the base | | |
| NEST-Q5 | Should stored formats be shared so a database can change backend? | Yes for durable values (NEST-D44), proven by test vectors. Changing backend on a database with data stays possible for the contract schema, but is not a supported or tested feature | Without shared formats, changing backend means resetting every password and session | | |
| NEST-Q6 | Is the end-to-end suite run in full against every backend in the merge queue? | No. On this backend: the conformance suite on every pull request that touches it; one smoke journey in the merge queue; the full Playwright suite every night, non-blocking, reported (ADR-0123) | The full suite in the queue for every backend, at the price of queue time | | |
| NEST-Q7 | TypeScript 6 for this backend while the applications may move to 7: a named catalog entry? | Yes, a `nest` catalog in `pnpm-workspace.yaml`, recorded in ADR-0102 as the single allowed exception to its one-version rule; that pnpm's strict catalog mode accepts named catalogs is verified in the first workspace slice | One TypeScript for all means the applications wait for NestJS | | |
| NEST-Q8 | Email wording: per-backend catalogs, or one shared set of `.po` files read by every backend? | One shared set: the `.po` catalogs of `contract/emails/`, read here with `gettext-parser`; React Email stays for the layout (NEST-D22) | Per-backend catalogs (Paraglide JS here): a second translation effort and wording that can drift between backends | | |
| NEST-Q9 | Which licenses does the npm dependency tree add to ADR-0094's list? | Listed by the first scan of this backend's lockfile, added to ADR-0094 as a dated amendment by a pull request that says why. Whether an addition "rewrites an accepted record" is the owner's question | A dependency under a refused license is replaced | | |
| NEST-Q10 | `scripts/` is a Python project. Does a Nest.js-only project keep Python for the repository's own checks? | Yes: `scripts/` is tooling, pinned by mise and uv, independent of the backend | The checks are rewritten in TypeScript for projects with no Python | | |
| NEST-Q11 | One image per backend, or one Dockerfile with a build argument? | One Dockerfile per backend (`infra/docker/Dockerfile.nest`), the same stack files with the image as a parameter | A single parameterized Dockerfile is harder to read and to scan | | |
| NEST-Q12 | Which name for the folder and the package? | `backend-nest/` and `packages/auth-nest/` | Renaming is mechanical before the first slice, costly after | | |

## Decisions

P1 decisions have a record; P2 and P3 are decided here. "By: agent" everywhere: all are proposals for the owner.

**P1**

- NEST-D1 (by: agent): The contract is the committed files of `contract/`; the Nest.js backend generates its own documents in OpenAPI 3.1, and CI compares generated clients and documents (oasdiff), both blocking gates, and behavior (the conformance suite). Why: three checks for three kinds of drift, no change to the base, and a Nest.js-only project can still produce its contract. ADR: ADR-0120 (source of truth and comparison), ADR-0125 (what compatible means, dated gaps). These shared records replace ADR-0150
- NEST-D2 (by: agent): NestJS 12. Why: employability and a given structure. ADR: ADR-0151
- NEST-D7 (by: agent): Drizzle ORM (builder API) on `pg`, explicit unit of work. Why: nothing implicit, locking reads, configurable types; Prisma is mid-rewrite. ADR: ADR-0153
- NEST-D8 (by: agent): Nest.js migrations are SQL files with up and down parts run by dbmate; they must produce `contract/schema.sql` exactly. Each backend owning its migrations is the shared rule of ADR-0121. Why: the base and the per-language authentication packages do not change; ADR-0075 can be followed. ADR: ADR-0154 (the Nest.js tool), ADR-0121 (who owns the schema, the comparison)
- NEST-D9 (by: agent): The three levels as folders, Nest modules as wiring, pure rules, union outcomes, guards throw, dependency-cruiser. Why: the same architecture in every backend. ADR: ADR-0158
- NEST-D10 (by: agent): zod 4 on NestJS's `schema` option; `@nestjs/swagger` writes the document, set to OpenAPI 3.1. Why: one validation library in the repository's TypeScript. ADR: ADR-0155 (shared comparison rules: ADR-0120)
- NEST-D11 (by: agent): Authentication rewritten as the versioned package `packages/auth-nest`, proven by the shared security suite. Why: a library with its own API cannot answer the base's contract. ADR: ADR-0156 (shared specification: ADR-0122)
- NEST-D12 (by: agent): pg-boss behind the task interface. Why: enqueue in the caller's transaction, documented. ADR: ADR-0157
- NEST-D14 (by: agent): The conformance suite is black-box, in TypeScript with Vitest, run against each backend's production image. Why: the toolchain every derived project keeps. ADR: ADR-0124 (shared record; it replaces ADR-0160)

**P2**

- NEST-D3 (by: agent): Node.js 26, the Active LTS. Why: the only runtime NestJS supports; `Temporal`. Alternatives: Bun, Deno. ADR: ADR-0152
- NEST-D4 (by: agent): Express 5 adapter. Why: NestJS's default, as ADR-0087 kept FastAPI's. Alternatives: Fastify 5, the `node:http` adapter. ADR: ADR-0152
- NEST-D5 (by: agent): ESM, TypeScript 6 strict with `exactOptionalPropertyTypes` and `noUncheckedIndexedAccess`. Why: NestJS 12's default and what its tools support. ADR: ADR-0152
- NEST-D13 (by: agent): `Temporal` for instants and dates, strings for decimals, `Date` banned. Why: microseconds. ADR: ADR-0159
- NEST-D16 (by: agent): The transaction handle is always an explicit argument; no `@Transactional()` decorator, no request-scoped provider. Why: ADR-0053's type-level guarantee and ADR-0054's explicit context. ADR: ADR-0153, ADR-0158
- NEST-D18 (by: agent): `@node-rs/argon2` for password hashing, same parameters as FastAPI. Why: PHC strings, no install script. Alternative: `argon2`; Node's `crypto.argon2` when it gains PHC helpers. ADR: ADR-0156
- NEST-D22 (by: agent): Email: an `EmailSender` interface in `core/`; nodemailer (SMTP) to Mailpit in development and CI; Resend in production, through its Node SDK if the adapter can set timeouts and the idempotency key on it, otherwise its HTTP API through the helper of NEST-D24 (checked in NEST-S7). Templates are React Email components (`react-email` 6), each rendered to HTML and text by the worker; texts come from the shared gettext `.po` catalogs of `contract/emails/` (message identifiers, named values and link form per email), read with `gettext-parser` behind one small `core/` function that takes the recipient's language explicitly; Paraglide JS is not used for emails. Why: React Email is maintained by the chosen provider and typed; the texts exist once for every backend, so one translation effort and no drift. Alternatives: MJML 5 with template functions; Nunjucks sharing the Jinja2 templates (fragile); per-backend Paraglide catalogs (NEST-Q8). To check with the first email: plural forms and named values read from a `.po` file by `gettext-parser` (a parser, not a full gettext runtime), and that the catalogs are loaded once at start, not per email. ADR: none
- NEST-D23 (by: agent): Files: the `FileStorage` interface of ADR-0055 with the same operations; `local` on `node:fs` with HMAC-signed URLs; `s3` on `@aws-sdk/client-s3` and `@aws-sdk/s3-request-presigner` (version 3), with `requestChecksumCalculation` and `responseChecksumValidation` set to "when required" for third-party providers (ADR-0056), tested against SeaweedFS with the same contract suite; type detection from the first bytes with `file-type`. Why: the AWS SDK is the reference client (84 million downloads a week) and natively asynchronous, so no thread is needed. Alternatives: `s3mini` (small, 51,000 downloads), the MinIO client (its server is archived). Documented difference: no native Google or Azure backend. ADR: none
- NEST-D24 (by: agent): External calls: Node's built-in `fetch` with one undici `Agent` per service (connection limit as the concurrency limit, connect timeout), an `AbortSignal` for the total deadline, and `cockatiel` 4 for retries with backoff and jitter; one helper in `core/` holds the defaults of ADR-0065, and only adapters import it (dependency-cruiser). `axios`, `got`, `ky` and `node-fetch` are banned. Why: no HTTP dependency to follow (axios had a compromised release on 31 March 2026), and a retry library with safe defaults in place of a hand-written loop. Alternative: `ky`, which retries by itself but hides the connection pool. ADR: none
- NEST-D26 (by: agent): The problem code registry is the data file `contract/problem-codes.json`; this backend generates its typed constants and its `problem()` helper from it, and one global exception filter writes every response. Why: a registry in one backend's code cannot be shared. ADR: ADR-0120, ADR-0155
- NEST-D31 (by: agent): OpenTelemetry JS SDK 3 with the instrumentations for `http`, Express, NestJS, `pg`, undici and pino, pinned as one set and loaded before the application (`--import`, with the ESM loader hook the project documents); export off without an endpoint; the in-memory exporter in tests; logs written by pino, not by the OpenTelemetry logs signal, which is still in development. Why: the same split as ADR-0050. To check in NEST-S0: that the ESM hook gives `http.route` and `pg` spans under NestJS 12; fallback, compile this backend to CommonJS, which NestJS 12 still supports. ADR: none
- NEST-D33 (by: agent): Tests: Vitest 5 (what NestJS 12's ESM starter uses) with `unplugin-swc`; `supertest` against the application in process; requirement IDs in test titles (`it("NEST-R18: …")`). Alternative: Jest 30, NestJS's CommonJS default. ADR: none
- NEST-D36 (by: agent): Lint and format: Biome, as for the rest of the repository's TypeScript, with `unsafeParameterDecoratorsEnabled` on and `useImportType` off for this folder (that rule rewrites the import of an injected class into a type import, and injection then fails at run time); plus typescript-eslint limited to three type-aware rules (`no-floating-promises`, `no-misused-promises`, `await-thenable`). Why: Biome parses NestJS's decorators and carries the bans of ADR-0047, but its own rules for unawaited promises are still experimental eighteen months after they appeared, and an unawaited database call is the most dangerous mistake in this code; ADR-0027 names "ESLint for the missing rules only" as its fallback. Alternatives: Biome's experimental rules alone, with a canary file that must fail; oxlint, NestJS 12's new default (its type-aware maturity was not verified). Revisit when Biome's rules are stable. ADR: none
- NEST-D37 (by: agent): Types reach the applications through the contract only: the applications import the generated client, never `backend-nest`; the backend imports neither the generated client nor `packages/shared` in its source (tests may compare types with the client). Why: the applications must stay independent of which backend runs. ADR: none
- NEST-D38 (by: agent): The command line is `commander` with a NestJS standalone application context (`NestFactory.createApplicationContext`), in `src/cli.ts`. Why: `nest-commander` is CommonJS with no release since August 2026; the standalone context is the documented way to reach the services without a server. ADR: none
- NEST-D40 (by: agent): The image mirrors ADR-0100: `infra/docker/Dockerfile.nest`, built from the repository root with an allow-list context; a Node stage builds the web application and the backoffice; a Node stage compiles the backend and produces its production dependencies (`pnpm deploy --prod`); the final stage is the Alpine variant of the pinned Node.js version, with `npm` and `corepack` removed, the compiled backend, its migrations, the two built interfaces and the dbmate binary; a numeric account with no rights; exec-form command, no `HEALTHCHECK`; scanned by Trivy at every severity. To check in NEST-S0: every native dependency has a musl build (`@node-rs/argon2`). Alternatives: Debian slim (more unfixed findings), distroless (moving tags). ADR: none
- NEST-D44 (by: agent): Durable stored values use shared formats, written in `contract/stored-formats.md` with vectors in `contract/auth-vectors.json`. Why: it makes "interchangeable" true for data and costs nothing if decided first. ADR: ADR-0121, ADR-0122, ADR-0156
- NEST-D46 (by: agent): The CI and task layout: tasks suffixed `:nest` (`dev:api:nest`, `dev:worker:nest`, `test:nest`, `test:unit:nest`, `lint:nest`, `typecheck:nest`, `migrate:nest`, `db:revision:nest`, `generate:openapi:nest`, `build:image:nest`); the `BACKEND` setting (default `fastapi`; built by CTR-S13) chooses which backend `mise run dev`, `mise run e2e` and `mise run conformance` start. Task names are `<task>:<backend>` and CI job names `<job> (<backend>)`, the same for every backend. CI jobs: `lint (nest)`, `typecheck (nest)`, `test (nest)`, `contract-compare (nest)` (identical generated client and no oasdiff difference, both blocking), `schema-compare (nest)`, `image (nest)`, `conformance (nest)`, on every pull request that touches this backend, `contract/` or `conformance/`; `smoke (nest)` in the merge queue; `end-to-end (nest)` every night, non-blocking. `ci_plan.py` gets a rule for `backend-nest/`, `packages/auth-nest/`, `contract/` and `conformance/`. Why: one entry point (ADR-0035) and the path-based selection the project already has. ADR: none

**P3**

- NEST-D6 (by: agent): SWC compiles, `tsc --noEmit` checks. ADR: ADR-0152
- NEST-D15 (by: agent): `pg` as the driver. ADR: ADR-0153
- NEST-D17 (by: agent): UUIDv7 from one helper, on the `uuid` package. ADR: ADR-0159
- NEST-D19 (by: agent): `openid-client` 6 for OIDC, tested against the same mock provider. ADR: ADR-0156
- NEST-D20 (by: agent): Sessions and CSRF are written in the package from `node:crypto` and the `cookie` package; no session or CSRF library. ADR: ADR-0156
- NEST-D21 (by: agent): Rate limiting is the atomic statement of ADR-0085 in the package; not `@nestjs/throttler`, not `rate-limiter-flexible`. ADR: ADR-0156
- NEST-D25 (by: agent): Webhooks: NestJS's `rawBody` option; signatures checked with the provider's library (Svix for Resend) or `standardwebhooks`, compared in constant time. Why: ADR-0066 as written. ADR: none
- NEST-D27 (by: agent): Pagination, sorting, merge patch, ETag and idempotency helpers are written once in `core/`. ADR: ADR-0155
- NEST-D28 (by: agent): Configuration: one zod schema parses `process.env` once at start into a frozen typed object, provided by a `core/` module; `process.env` is banned elsewhere. Not `@nestjs/config`: its `ConfigService.get("NAME")` looks values up by string. ADR: none
- NEST-D29 (by: agent): Feature flags exactly as ADR-0089: a typed list in the settings, `FLAG_<NAME>` variables, a guard answering `404`. No OpenFeature (its NestJS module does not list NestJS 12). ADR: none
- NEST-D30 (by: agent): Logs: pino 10 through `nestjs-pino` 5, JSON lines, the required keys of the parity table, pino's `redact` for known sensitive keys plus the checks of ADR-0050; `console` banned. ADR: none
- NEST-D32 (by: agent): Start-up checks, health routes and shutdown are the application's own code; not `@nestjs/terminus`, whose shutdown delay cannot express the full order. ADR: ADR-0152
- NEST-D34 (by: agent): One database per test from a migrated template, with the hardened clone and drop helper, the per-worker template, the cache keyed on the migrations and the real roles of ADR-0031 and ADR-0081, as a Vitest fixture that a test asks for; no library. ADR: none
- NEST-D35 (by: agent): pnpm, as a member of the one workspace; the version the workspace pins (ADR-0102). pnpm's defaults (a release-age delay, dependency build scripts refused unless listed) are kept, and the list of allowed build scripts is explicit. ADR: none
- NEST-D39 (by: agent): The backoffice is a second assembly module and entry point (`backoffice.ts`), with the host-name check, the cookie `__Host-operator-session` and its Origin, the operator routes under `/api/operator`, the operator identity and sign-in in `platform/operators/` (own tables, no grant on an account, no session audience) and `runtime_settings`, as ADR-0113 to ADR-0119, ADR-0190 and ADR-0191 state; a test compares the two route tables. ADR: none
- NEST-D41 (by: agent): Placement: `backend-nest/` and `packages/auth-nest/`, each with its `AGENTS.md`. ADR: ADR-0158
- NEST-D42 (by: agent): Static files of the web application are served by a small handler of `core/` written to the rules of ADR-0082 (fingerprinted files cached for a year, `no-cache` on the page, a real `404` for a missing file, the page only for a navigation), with the security headers set in the same place (`helmet` 9 as the base of the header set, values from ADR-0099). `@nestjs/serve-static` does not express the fallback rules. ADR: none
- NEST-D43 (by: agent): Security checks: OSV-Scanner on the workspace lockfile and CodeQL's JavaScript and TypeScript analysis already cover this backend; Biome's security rules stand where Ruff `S` does; Trivy on the image. ADR: none
- NEST-D45 (by: agent): The operators' second factor uses the Node libraries ADR-0116 lists: otplib for TOTP, `@simplewebauthn/server` for passkeys; versions and maintenance are confirmed when that slice is built. ADR: none

**Changed by consolidation**

Each entry records a ruling of `RECONCILIATION.md` that changed this spec. All are defaults for the owner, as the rulings are.

- NEST-D47 (from consolidation, R5): Parity policy is dated gaps, not strict parity. The reference never waits; `backend-nest/conformance-gaps.toml` lists each missing case or operation with a reason and an end date; the conformance run skips them and fails on anything else. An operation that is a gap is absent from this backend's generated document; before both document gates the gap operations are removed from the committed document too (R28), so the backend writes no schema for a route it has not built. Changes NEST-Q2's default, NEST-R2, NEST-R3, NEST-R6 and the slices. ADR: ADR-0125
- NEST-D48 (from consolidation, R20): Records 0150 and 0160 are not used; NEST-D1 and NEST-D14 point to the shared ADR-0120, ADR-0124 and ADR-0125. ADR-0154 is narrowed to the Nest.js migration tool; schema ownership is ADR-0121. ADR-0155 and ADR-0156 keep what is specific to Nest.js and point to ADR-0120 and ADR-0122. ADR: as named
- NEST-D49 (from consolidation, R1, R2, R6): One set of file names under `contract/`. `contract/behavior.md` and `contract/proofs.md` become `contract/behavior-cases.md`; stored formats move to `contract/stored-formats.md`; the schema snapshot is `contract/schema.sql` (normalized `pg_dump`; the catalog script first proposed here is the fallback if `pg_dump` output proves unstable); the operator document is `contract/openapi-operator.json`. This backend generates OpenAPI 3.1; two blocking gates: the identical generated client and no oasdiff difference (R29). ADR: ADR-0120, ADR-0121
- NEST-D50 (from consolidation, R8): Validation errors: at least one entry for a shape error, all violated constraints for a well-shaped body, codes named by constraint. zod reports every issue, so this backend usually lists more than the minimum; nothing is truncated to imitate another backend. ADR: ADR-0155
- NEST-D51 (from consolidation, R9): Email texts come from the shared `.po` catalogs of `contract/emails/`; React Email stays for the layout; Paraglide is not used for emails. Changes NEST-D22 and NEST-Q8's default. ADR: none
- NEST-D52 (from consolidation, R10, R11): Only the required command set of `contract/commands.md` is built, not the catalog of ADR-0074 (changes NEST-R30 and NEST-S7). A job shown outside pg-boss has at least the fields `id` (opaque text), `status` (`pending`, `running`, `succeeded`, `failed`, `canceled`), `stalled` (boolean) and `created_at`; a surface may add its own (the operator API does). The operator commands are `operators create`, `operators reset` and, only under `contract/conformance.env` or in development, `operators totp-code`. Under the conformance settings the backend accepts a fixed TOTP secret for the operator the suite creates; a start-up check refuses that setting in production. ADR: ADR-0157
- NEST-D53 (from consolidation, R12): Tests on this backend: its own tests, client, schema and conformance checks on every pull request that touches it (a change in `contract/` or `conformance/` touches every backend); one smoke journey in the merge queue; the full Playwright suite every night, non-blocking. Changes NEST-Q6's default, NEST-R8 and NEST-D46. ADR: ADR-0123
- NEST-D54 (from consolidation, R13): This backend starts once the example feature (`items`) exists and after the mobile session routes exist on FastAPI; the contract preparation is done during the base's first steps; Rust follows. Mobile (NEST-S8) and backoffice (NEST-S9) are the last slices, declared gaps until then. ADR: none
- NEST-D55 (from consolidation, R14, R15, R16): Operators are a separate identity with their own tables and their own small sign-in module in `platform/operators/`, using the primitives and the pure second-factor functions that `packages/auth-nest` exports. No session audience, no operator grant, no admission check in the package. Names: `/api/operator`, `contract/openapi-operator.json`, `packages/operator-api-client`, `__Host-operator-session`. Changes NEST-R24, NEST-R33, NEST-D39, NEST-D45 and NEST-S9. ADR: ADR-0116 (operators), ADR-0122 (accounts), ADR-0190, ADR-0191
- NEST-D56 (from consolidation, R17, R19): The mobile additions are accepted as the mobile spec lists them and are all in NEST-S8; each has a `CONF-` case, or a `CASE-` where HTTP cannot see it (R32); the operator API never accepts the bearer transport. The mobile framework record is ADR-0138; ADR-0101 is the end-to-end stack (this spec and its records cited neither, so nothing was renamed). ADR: ADR-0107, ADR-0111, ADR-0135
- NEST-D57 (from consolidation, R18, R21, R22, R24): One pnpm version for the workspace, with this backend's catalog needs written in ADR-0102; folder names as in *Constraints*; license additions as dated amendments with the first lockfile; six fractional digits, `Date` banned, opaque values private to this backend (already ADR-0159). ADR: ADR-0102, ADR-0159

## Rejected alternatives

- Fastify alone, Hono, Elysia on Bun, AdonisJS, tRPC, Express alone: rejected because of structure, job market or contract fit (ADR-0151).
- Prisma: rejected because it is in the middle of a rewrite and lacks locking reads and microsecond instants (ADR-0153).
- TypeORM and MikroORM: rejected because of implicit loading or implicit writes (ADR-0153).
- Better Auth, Auth.js, Passport, an identity server: rejected because the authentication API and tables are part of the shared contract (ADR-0156).
- BullMQ: rejected because it needs Redis, or lacks the transactional enqueue on PostgreSQL (ADR-0157).
- `class-validator` and `class-transformer`: rejected because unmaintained in part and blind to absent versus `null` (ADR-0155).
- Drizzle Kit as the migration runner: rejected because forward-only (ADR-0154).
- A shared set of SQL migrations: not chosen because it changes the base and the packaging of the authentication migrations (ADR-0121, where it is recorded as the option to take if the owner prefers one schema history); kept as NEST-Q4.
- Contract-first schemas generated from the reference document: rejected because a Nest.js-only project could no longer produce its contract (ADR-0120).
- Strict parity (every contract change green on this backend in the same pull request): replaced by dated gaps, because the reference must never wait (ADR-0125); kept as NEST-Q2.
- Paraglide messages for email texts: replaced by the shared `.po` catalogs, so the texts exist once (NEST-D51).
- An operator as an account holding a grant, with a session audience: replaced by a separate operator identity (ADR-0116).
- The full command catalog of ADR-0074 in this backend: not built, because the operator API is the complete operations surface (NEST-D52).
- `@Transactional()` through `AsyncLocalStorage`: rejected because the transaction becomes invisible (ADR-0158).
- JavaScript `Date`: rejected because of precision (ADR-0159).
- pytest or Hurl for the conformance suite: rejected because of the toolchain a derived project keeps, and of expressiveness (ADR-0124).

## Slices

Feature flag: none — the backend lives in its own folder and is not deployed; every slice is usable alone. Cleanup: not applicable.

Each row is a stage, mirroring a step of the base's own work (its Behavior column names what it mirrors); a stage is several pull requests, one per bullet of its description in the rationale below. The backend starts once the example feature (`items`) exists and after the mobile session routes (ADR-0107) exist on FastAPI (NEST-Q1); a later stage starts only when the base has finished the same stage and the listed prerequisites exist.

Parity is reached slice by slice. NEST-S0 creates `backend-nest/conformance-gaps.toml` with everything not built yet, each line with a reason and an end date; each slice removes the lines it closes. A slice is done when its conformance cases pass with their gap lines removed. The reference never waits for a slice.

| Slice | Behavior | Requirements | Safe on main | PR | Report | Status |
|---|---|---|---|---|---|---|
| NEST-S0 | Empty shell: workspace member, NestJS skeleton with typed settings, pool, unit of work, health routes, start-up checks and ordered shutdown; dbmate with the identity table; test database fixture; Biome, typescript-eslint, `tsc`, dependency-cruiser; telemetry and logs; flags; image, Trivy; serving the web application with security headers; CI jobs; `generate:openapi:nest` (OpenAPI 3.1) and this backend's entries in the comparison jobs (the machinery is built by CTR-S13; this slice uses it), with every operation not built yet absent from the document and listed in `conformance-gaps.toml`; the check that the `pg_dump` comparison with `contract/schema.sql` is stable | R1, R2, R4, R7, R32, R34 to R38 | usable alone | | none | todo |
| NEST-S1 | One thin path: task interface on pg-boss with its acceptance test; worker entry point; problem details and the code registry; `GET /api/config`; email outbox to Mailpit, with texts read from `contract/emails/`; `packages/auth-nest` first path (sign-up by email, completion, sign in, sign out, sessions, CSRF, argon2id); personal organization and `profiles` | R3, R5, R9, R18 to R24 | usable alone | | none | todo |
| NEST-S2 | Accounts completed: reset, email change, sign out everywhere, re-authentication, rate limiting, OIDC adapter, account settings with optimistic locking, security suite and consumer test | R3, R13, R14, R23, R24 | usable alone | | none | todo |
| NEST-S3 | Organizations: memberships, `can()`, the organization guard, the flows of C11, `audit_events` and the Activity route, the privilege tests | R16, R25, R26, R31 | usable alone | | none | todo |
| NEST-S4 | The example feature `items` with pagination, sorting, PATCH, ETag; idempotency keys; the seed command | R10 to R16, R30 | usable alone | | none | todo |
| NEST-S5 | Files: interface, `local` and `s3`, contract tests, item attachments, storage tasks | R27 | usable alone | | none | todo |
| NEST-S6 | Data and privacy: account deletion and export, inactive accounts, every purge of the retention registry | R21, R31 | usable alone | | none | todo |
| NEST-S7 | Ready for production: Resend adapter, webhook reception, sampling, the required command set of `contract/commands.md` completed (the operator commands arrive with NEST-S9), the shutdown case of `conformance/process/` (R50) passing on the final image | R28 to R30, R32 | usable alone | | none | todo |
| NEST-S8 | Mobile support (ADR-0107, ADR-0111, ADR-0135), once built on the reference; declared gaps until then: bearer issuance (`404` while its setting is off) and the bearer transport on every authenticated route; lifetimes per transport; the CSRF rule for a request with no `Origin` and no cookie; `sessions.client_name`; the version gate and the `mobile` fields of `GET /api/config`; provider sign-in for the application (PKCE, single-use code, exchange route); the two `/.well-known/` routes; `App-Platform` and `App-Version` on spans and metrics. Push is reserved, not built | R17, R24, R34, R36 | usable alone | | none | todo |
| NEST-S9 | Operator API and backoffice (ADR-0113 to ADR-0119, ADR-0190, ADR-0191), once built on the reference; declared gaps until then. First the minimum: second entry point on its own host name, operator identity (own tables, sign-in under `/api/operator/auth`, TOTP, cookie `__Host-operator-session`), request rules, roles and capabilities, manifest and config, the operators, accounts and health modules, `ops.*` and `access.*` audit events, `GET /api/operator/audit-events`, the operator commands (`operators create`, `operators reset`, and `operators totp-code` under the conformance settings or in development). Then, module by module, each a gap until built: organizations, items, the dashboard summary, jobs, emails, webhooks, files, global search, runtime settings (maintenance and the announcement), CSV export, passkeys | R5, R30, R31, R33 | usable alone | | none | todo |

### Slicing rationale

The stages are the base's, in the same order and for the same reason: NEST-S1 goes once through the riskiest mechanisms (transaction and commit, job, email, session, test databases) while a wrong design is cheap to change. Each stage ends with CI green, including the parity jobs for everything built so far, with its gap lines removed from `conformance-gaps.toml`, and with its proofs.

**Prerequisites in the base, before NEST-S0** (the base's work, done during the base's first steps): the `contract/` folder with `contract/openapi.json`, operation identifiers of the form `<resource>_<action>` and explicit component names; `contract/problem-codes.json`; `contract/schema.sql` and the task that writes it; `contract/behavior-cases.md`, `contract/stored-formats.md` and `contract/auth-vectors.json`; `contract/settings.md`, `contract/commands.md` and `contract/conformance.env`; `contract/emails/`; the conformance suite in `conformance/` and its stack, with the cases of the stages already built; the end-to-end stack taking the backend image as a parameter.

**Also before NEST-S0, or together with it: CTR-S13.** It builds the comparison machinery: the normalization script for documents, the `BACKEND` setting and the suffixed tasks, the comparison jobs (documents and schema), the gap file format and its reader, and `docs/backends.md`. NEST-S0 uses this machinery and adds this backend's entries; it does not build it.

**What NEST-S8 builds** (the mobile spec's Contracts table, "What the mobile application needs from the API, whatever the backend": its new or changed points). These are built: bearer issuance; the bearer transport (`401` with `WWW-Authenticate: Bearer`, cookie and bearer together refused with `400`, a token refused on the other transport, never logged); bearer lifetimes of 90 days idle and one year absolute, as settings, with a start-up refusal when idle exceeds absolute (a `CASE-`); a sensitive change ends the other sessions and keeps the current bearer token; the CSRF text change; `sessions.client_name` (one migration of the package's series); the version gate; the second ending of the OIDC callback and the exchange route; the two `/.well-known/` routes, built from settings, `404` when unset, served before the web fallback; the two headers on the request span and as a metric dimension. Point 15 (push) is reserved: no route, no table, until a project asks. Point 16 (nothing in a released schema is removed or narrowed) is a rule this backend follows from NEST-S0. Route names stay proposals until the base's default content is read.

**What NEST-S9 builds** (the backoffice's 14 requests to every backend, numbered below):

- The second assembly, refusing other host names; the public assembly serves nothing under `/api/operator` (item 1).
- The operator API equal to `contract/openapi-operator.json`: one list and one detail route per resource with the public list contract; one `POST` per operation with `reason` and a required `Idempotency-Key`; the refusal codes (`operator_session_required`, `capability_required`, `step_up_required`, `operation_not_available`, `last_lead`); the extensions `x-operator-capability` and `x-operator-operation`, written with `@ApiExtension` (items 2, 3).
- The operator identity and sign-in of ADR-0116 in `platform/operators/`: invitation with link and enrollment code, password, second factor, fresh proof, 30 minutes idle and 12 hours absolute, no recovery by email. It uses the primitives of `packages/auth-nest` and its pure second-factor functions; the package still knows no operator table (items 4, 5).
- Request rules: `Sec-Fetch-Site: same-origin` on every request, the Origin check and custom header on unsafe methods, no CORS, the optional `OPERATOR_ALLOWED_NETWORKS`, rate limits per operator (item 6).
- Roles `support`, `operations`, `lead` and their capabilities, the same list as every backend; `can()` accepts an operator as actor; the last-`lead` rule under a lock (item 7).
- Audit: `ops.*` events in the operation's transaction, `access.*` events once per operator, target and hour, `access.operator.*` sign-in events (item 8).
- Discovery: `GET /api/operator/manifest`, `GET /api/operator/config`, `GET /api/operator/auth/session`, `available_operations` in every detail response (item 9).
- Jobs, emails, webhooks and files in engine-neutral shapes; job statuses as in NEST-D52 (item 10).
- `runtime_settings`, the `503 maintenance` behavior of the public API and the `maintenance` and `announcement` fields of `GET /api/config` (item 11); streamed CSV export, 10,000 rows at most (item 12).
- The commands `operators create` (the first operator) and `operators reset` (an operator's access), and `operators totp-code`, which exists only under `contract/conformance.env` or in development (item 13; the rest of the required set exists since NEST-S7). Under the conformance settings the backend accepts a fixed TOTP secret for the operator the suite creates; the start-up check of NEST-R32 refuses that setting in production.
- Operator identifier and capability on spans and logs, a counter per operation (item 14).

The conformance suite needs `GET /api/operator/audit-events` and the command that creates an operator to read audit events. Until NEST-S9 builds them, the conformance cases that depend on them are declared gaps, and this backend's own tests cover the audit rules of NEST-S3.

**Proofs per stage** (the base's proofs, restated; each is a test, seen failing once).

- **S0.** `mise run setup` then `BACKEND=nest mise run dev` start the API and the web application on a clean machine. The API refuses a database that is behind, another project's database and one with no identity. On a real process, `/readyz` fails before connections are refused and an open request completes. `db:revision:nest` writes into the application's series. Every check is made to fail once: a boundary rule, an unawaited promise, an injected class imported as a type, a wrong OpenAPI name, a schema difference. The web application's health page works against this backend with the unchanged client.
- **S1.** `mise run dev` starts the worker with the API. Both refuse a database that is behind, with two migration series. Rolling back leaves no job, committing leaves exactly one, and nothing is visible to another connection before the commit. The queue's schema installs on an empty database and upgrades an existing one. A killed worker's job runs again. A failing commit gives the client an error. No transaction span is open during an external call. The cookie test of ADR-0082 passes in the three browsers. The end-to-end sign-up, reading the email in Mailpit, passes unchanged.
- **S2.** The reference journey of ADR-0034. The OIDC refusals. A provider announcing an existing address never attaches to that account. Rate limits hold across two processes and count failed attempts. Sign-up works with no network. A cookie request with a bogus bearer header is still checked for CSRF. The built package installs and runs in the isolated consumer project. A password hash written by the FastAPI backend verifies here, and the reverse.
- **S3.** Two simultaneous last-owner changes leave one owner, with no deadlock. Every organization route answers `404` to a non-member, by the conformance suite's generic test. The database rejects a reference to another organization. The application role cannot update or delete a log line.
- **S4.** Identical concurrent requests with one idempotency key create once, and another route, organization or body never receives an unrelated response. A nested partial update keeps sibling settings. The `ETag` survives the real proxy. Timestamps come out in UTC with six digits whatever the session's time zone. An endpoint runs at most its declared number of queries, read from the trace.
- **S5.** Reusing an upload address after completion changes nothing served. A slow upload and the cleanup of stale uploads cannot both win. An oversized upload is cut mid-stream. Reconciliation counts without deleting.
- **S6.** Account deletion completes after the account is blocked; an export is refused once access is revoked; one account's export cannot be downloaded by another. A unique marker sent through a reset, an invitation, an upload and a failing validation appears in no log and no span.
- **S7.** The shutdown case of `conformance/process/` (R50) passes on the final image; there is no Nest.js-own shutdown test. A fake service sending one byte per second is abandoned at the deadline. A webhook with a bad signature, an old timestamp or a duplicate identifier behaves as ADR-0066 says.
- **S8, S9.** The proofs the mobile and backoffice specs state for the server side, by the conformance suite's folders for them.

## Contracts

- `contract/openapi.json`, `contract/openapi-operator.json`: the committed documents (base prerequisite; the operator one arrives with the backoffice). This backend's own output, in OpenAPI 3.1: `backend-nest/openapi.generated.json` and `backend-nest/openapi-operator.generated.json`, never committed in the scaffold (S0, S9). A derived project that keeps only this backend writes the files of `contract/` from them.
- `contract/problem-codes.json`, `contract/behavior-cases.md`, `contract/stored-formats.md`, `contract/auth-vectors.json`, `contract/settings.md`, `contract/commands.md`, `contract/conformance.env`, `contract/emails/` (base prerequisites; ADR-0120, ADR-0122, ADR-0123).
- `contract/schema.sql` and `contract/schema-exclusions/nest.txt` (the first is a base prerequisite, the second is written in S0 and S1; ADR-0121, ADR-0154).
- `backend-nest/conformance-gaps.toml`: the dated gaps of this backend (S0 onward; ADR-0125). `docs/backends.md` shows the parity table generated from it.
- `backend-nest/migrations/*.sql` (S0 onward) and `packages/auth-nest/migrations/*.sql` (S1 onward).
- `backend-nest/src/db/schema.ts`: the registry of table definitions (S0).
- `backend-nest/src/platform/tasks/api.ts`: `defineTask`, `enqueue(tx, task, arguments)` (S1).
- `backend-nest/src/core/unit-of-work.ts`: the three forms of the block (S0, completed in S1 and S3).
- `packages/auth-nest`: `AuthModule.register`, the three ports, the guards, the public service functions (S1, S2).
- `backend-nest/src/core/storage/file-storage.ts`: the `FileStorage` interface (S5).
- `backend-nest/src/platform/operators/`: the operator tables, sign-in and capabilities (S9).
- `conformance/`: the shared suite, TypeScript with Vitest (base prerequisite; grows with each stage; ADR-0124).
- `infra/docker/Dockerfile.nest` (S0).

## Test plan

| Requirement | Level(s) | Tests |
|---|---|---|
| NEST-R1, R2 | CI check | `contract-compare (nest)`: both documents normalized, then two blocking gates for the public and the operator document: the generated clients compared byte for byte, and oasdiff reporting no difference; the generated document says 3.1; unnamed operation or component refused |
| NEST-R3, R8 | e2e | `conformance (nest)` on every pull request that touches this backend, `contract/` or `conformance/`: declared gaps skipped, an undeclared difference or an expired date fails. The smoke journey with `BACKEND=nest` in the merge queue. The full Playwright suite every night, reported |
| NEST-R4 | integration | `schema-compare (nest)`: `pg_dump --schema-only` of a database migrated by this backend, normalized, compared with `contract/schema.sql` after removing the objects of `contract/schema-exclusions/nest.txt`; privileges included; up, down, up on every migration |
| NEST-R5 | integration | The vectors of `contract/auth-vectors.json` verify here; values written here have the forms of `contract/stored-formats.md` |
| NEST-R6, R7 | CI check | Every `CASE-` identifier of `contract/behavior-cases.md` is the prefix of a test name here, or a declared gap; settings compared with `contract/settings.md`; commands compared with the required set of `contract/commands.md` |
| NEST-R9 | unit, integration, e2e | Mapping from zod issues to codes (table of cases); one shape fault at a time gives at least one entry, several broken constraints give all of them; allow-list of parameters; `405`, `413`, malformed JSON; errors returned versus declared; conformance `errors/` |
| NEST-R10 | unit, integration | Serializer with six digits; round trip of a microsecond value; session time zone changed; instant without offset refused |
| NEST-R11 to R15 | unit, integration, e2e | The tests each base record names, on `items`; conformance `items/` |
| NEST-R16 | integration | Concurrent unique creation; last owners in every combination, no deadlock |
| NEST-R17 | integration, e2e | Version gate cases; conformance `config/`; with NEST-S8, the `CONF-` cases of every mobile addition, the two `/.well-known/` routes included |
| NEST-R18, R19 | integration | The four unit-of-work tests of ADR-0009, written with the helper before any feature; transaction span absent during an external call |
| NEST-R20, R21 | integration (real engine) | The acceptance test of ADR-0157; killed worker; retry limit; the two kinds of task |
| NEST-R22 | integration, e2e | Outbox row and job in one transaction; content cleared; email read in Mailpit: recipient, language, subject from the shared catalog, exact form of the link |
| NEST-R23, R24 | unit, integration, e2e | Package tests for what HTTP cannot see; consumer test; conformance `auth/` against the application and the consumer |
| NEST-R25, R26 | unit, integration, e2e | `can()` as a table of cases; generic non-member test; cross-organization reference refused by the database |
| NEST-R27 | integration | One contract suite on `local` and on `s3` (SeaweedFS); the proofs of NEST-S5 |
| NEST-R28 | integration | Adapter against a fake server: slow byte stream, `429` with `Retry-After`, `503` then success; no zero or infinite timeout |
| NEST-R29 | integration | Signed fixture events: the cases of ADR-0066 |
| NEST-R30, R31 | integration | Command and audit record in one transaction; privilege tests with the real roles; purge boundary |
| NEST-R32 | integration (real process), conformance | Refusal of unsafe production settings, as `CASE-PROC-` tests; the refusals on a database that is behind or belongs to another project, and the shutdown order, by `conformance/process/` against the image |
| NEST-R33 | integration, e2e | Route tables compared; host-name refusal; the bearer transport refused on `/api/operator`; operator sign-in rules HTTP cannot see, as `CASE-` tests; the manifest equal to the document's extensions and to the modules really mounted; the operator part of the conformance suite |
| NEST-R34 | integration | In-memory exporter: required spans; log keys; the marker test of NEST-S6 |
| NEST-R35 | unit, CI check | Flag off answers `404`; `FLAG-CLEANUP` check |
| NEST-R36 | integration, e2e | Caching and fallback rules; `GET /api/config` holds only declared fields; cookie test behind the proxy |
| NEST-R37 | CI check | dependency-cruiser rules, each seen failing; module exports equal `api.ts` |
| NEST-R38 | integration | Clone with a session held open on the template still succeeds; application code connects with the application role |

## Closing

## Consolidation notes

- final check: two blocking gates (identical client and no oasdiff difference) in NEST-R1, NEST-R2, NEST-D49, the CI jobs and the test plan; normalization removes free text, R29, R48.
- final check: a gap operation is absent from the generated document (NEST-S0), and removed before both gates (NEST-D47), R28.
- final check: the rate-limit key is private, not a stored format, R31.
- final check: start-up refusals and the shutdown proof placed as `CASE-PROC-` and `conformance/process/`, R50; shared executable name, R51.
- final check: NEST-S9 names the three operator commands, R35, and lists every later module of the BKO spec, R15.
- final check: NEST-S8 uses the point numbers of the MOB spec's Contracts table (push is 15, the compatibility rule 16), adds the start-up refusal and the sensitive-change rule of point 4, and allows a `CASE-` where HTTP cannot see, R17, R32.
- final check: the `maintenance` and `announcement` fields of `GET /api/config` are named, R40; the Dockerfile path is `infra/docker/Dockerfile.nest`, as ADR-0123's tree, R21.
- section H: NEST-D52 says a job has "at least" the four fields, H1.
- section H: NEST-S7 and its proof use the shutdown case of `conformance/process/`, not a Nest.js-own test, H3.
- section H: the pnpm 12 check runs in MOB-S3, H4.
- section H: task `generate:openapi:nest` and CI jobs `contract-compare (nest)`, `schema-compare (nest)`, parallel to Rust's, H5.
- section H: the comparison machinery is built by CTR-S13, before or with NEST-S0, which uses it (NEST-D46, NEST-S0, the prerequisites), H8.
- section H: the extra storage command is removed from NEST-S5; only the required set exists, H10.
