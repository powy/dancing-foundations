# Architecture Decision Records

The technology and architecture choices of this project, one decision per file: `NNNN-<slug>.md`. This index lists each decision with its choice, a short reason and its status, grouped by topic; the record holds the alternatives, the justification, the discussion, what it depends on and its sources. What the project ships by default (pages, flows, example code, legal pages) is in [Default Content](../default-content.md).

## How to use

- **Context.** A general-purpose foundation for web applications that may grow into real products: choices favor foundations that do not need rewriting when a product succeeds. Development on Linux, and on Windows through WSL 2; macOS expected to work, not tested (ADR-0088).
- **Statuses.** *Proposed*: drafted, to review. *Accepted*: in force. *Superseded*: replaced by a later record, which it links to. *Rejected*: considered and not adopted, kept for its reasoning.
- **Format.** Each record states the context, the options in a table (chosen option first, then the real alternatives), the justification, a discussion when the trade-off needs depth, a *Depends on* line and its sources. The kit's template (`_template.md`) gives the same parts for a new record.
- **Numbers are permanent** and never reused. Retired: 0002 (project generation, dropped) and 0015 (example entity, moved to Default Content). Reserved: 0051 (telemetry backend, deferred to each project; see ADR-0050).
- **Changing a decision.** An accepted record is not rewritten: a change of mind is a new record that supersedes it and links to it, and the old record's status becomes *Superseded by ADR-NNNN*. Corrections that change no decision (a typo, a broken link, a clarified sentence) are allowed.
- **Proposed records.** The records proposed for several applications and several backends use 0102 to 0125, 0130 to 0138, 0151 to 0159, 0171 to 0174, 0176 to 0181, 0190 and 0191, listed in the last six sections of this index. Numbers 0170 and 0175 are not used: their content is in the shared records, mainly ADR-0124 and ADR-0125. Older specs and records that call the mobile, Nest.js or Rust spec, or their records, "proposed separately" or "not in the repository yet" were written before they were added.
- **Adding a decision.** Take the next free number (**0220**), copy `_template.md` to `NNNN-<slug>.md`, and add a row to this index in its topic, in the same pull request as the change it records (ADR-0005). If two branches take the same number, the second to merge renumbers; a CI check refuses duplicate numbers.
- **Order.** Records are grouped by topic below, not by number.
- **History.** The [changelog](changelog.md) lists the changes to this register up to its conversion to one file per decision; after it, git history and superseding records carry the history.

## Repository and project structure

| ID | Decision | Choice | Why | Status |
| --- | --- | --- | --- | --- |
| [ADR-0001](0001-repository-layout.md) | Repository layout | Monorepo | An API change and the frontend code using it belong in one commit; two applications do not need monorepo tooling. | Accepted |
| [ADR-0003](0003-code-organization.md) | Code organization | By feature; boundaries checked by Import Linter (backend) and dependency-cruiser (frontend) | Changes stay local to a feature, and module boundaries are enforced by tooling rather than hoped for. | Accepted |
| [ADR-0047](0047-code-style.md) | Code style | Functional core, imperative shell, explicit names; one way to do common things, alternatives banned by the linters; abstractions for a second use or an otherwise impossible test; comments for contracts and decisions | Business rules written as pure functions are testable without a database; explicit names help humans and agents read the code. | Accepted |
| [ADR-0091](0091-error-policy.md) | Error policy | Business outcomes returned as plain union types at every level, failures raised and handled once at the edge; decide, then write; route dependencies and frontend fetching raise | Nothing hidden: the type checker makes every caller handle every outcome, while bugs and outages keep one central path. | Accepted |
| [ADR-0089](0089-feature-flags.md) | Feature flags | Release flags only, in the typed configuration: off by default, per environment, checked at the edge (404, hidden entries), every flag on in tests, `FLAG-CLEANUP` comments checked by CI, warning after 8 weeks | Unfinished work merges without being exposed, with no new service, and every flag stays findable until it is removed. | Accepted |
| [ADR-0090](0090-vocabulary.md) | Vocabulary | One name per concept in `docs/glossary.md`; a person's registration is an account (`accounts`, `account_id`), never a user; US English everywhere | Synonyms make readers and agents wonder whether two names mean two things; one spelling lets a search find every occurrence. | Accepted |
| [ADR-0004](0004-agent-instructions-and-skills.md) | Agent instructions and skills | AGENTS.md + `.agents/skills/`; `.claude/` for Claude-only features; project rules in AGENTS.md, conventions, contribution rules and architecture in linked files; empty skills folder from the start; reviewers and method stay personal; the project kit's files adapted to mise, uv, pnpm and pytest, specs optional | Standard file locations are read by most agents without configuration; tool folders hold only what is tool-specific. | Accepted |
| [ADR-0049](0049-mcp-servers-for-agents.md) | MCP servers for agents | Deferred until a cross-tool standard exists; tool-agnostic rules only | No cross-tool standard exists yet, and a configuration frozen now would change within months. | Proposed |
| [ADR-0005](0005-decision-records.md) | Decision records | Architecture Decision Records, one file per decision in `docs/adr/`, numbers kept from the earlier register; a CI check refuses duplicate numbers | Records are versioned and reviewed with the code and readable by agents; the format of the owner's project kit. | Accepted |

## Backend

| ID | Decision | Choice | Why | Status |
| --- | --- | --- | --- | --- |
| [ADR-0006](0006-backend-framework.md) | Backend framework | FastAPI | Pydantic contracts, an OpenAPI schema generated from code that feeds the TypeScript client, and native async. | Accepted |
| [ADR-0087](0087-application-server.md) | Application server | uvicorn, started from the application's own module in production (`fastapi dev` in development); one process per container; signal handling replaced for ADR-0080's shutdown order | FastAPI's default in development and production; the one internal override is guarded by the shutdown test. | Accepted |
| [ADR-0007](0007-database.md) | Database | PostgreSQL | Constraints, JSONB, template databases for fast isolated tests, and managed hosting almost everywhere. | Accepted |
| [ADR-0008](0008-data-access-layer.md) | Data access layer | SQLAlchemy 2.0 | Explicit control and maturity; database models stay separate from API schemas. | Accepted |
| [ADR-0009](0009-database-access-mode.md) | Database access mode | Async | Expected projects are dominated by long external I/O (model calls, streaming); explicit rules keep async safe. | Accepted |
| [ADR-0010](0010-postgres-driver.md) | Postgres driver | psycopg 3 | One driver for async application code and for synchronous tools. | Accepted |
| [ADR-0011](0011-migrations.md) | Migrations | Alembic | A complete schema history from day one; every test run also runs the migrations. | Accepted |
| [ADR-0075](0075-production-migrations.md) | Production migrations | Zero downtime by default, announced maintenance as explicit exception; destructive change one release after the code stops using it; timeouts, isolated CONCURRENTLY revisions, data outside migrations; Squawk and old-code-on-new-schema test in CI | Deployments without downtime require migrations that the previous version of the code can still run against. | Accepted |
| [ADR-0012](0012-python-dependency-management.md) | Python dependency management | uv | One fast tool replaces pip, venv, pip-tools and pyenv, with the same commands on every platform. | Accepted |
| [ADR-0013](0013-python-lint-and-format.md) | Python lint and format | Ruff | One fast tool for lint and format, usable on every save and in hooks. | Accepted |
| [ADR-0096](0096-one-ruff-configuration.md) | One Ruff configuration | One `ruff.toml` at the root for every Python project; a rule for one folder is ignored elsewhere | Several files would repeat the rule set and drift, since `extend` replaces a table instead of completing it. | Accepted |
| [ADR-0014](0014-python-type-checking.md) | Python type checking | mypy (strict) | Strict typing catches regressions, including in agent-written code; mature Pydantic plugin. | Accepted |
| [ADR-0016](0016-account-settings-storage.md) | Account settings storage | 1:1 table, JSONB validated by Pydantic | Settings are read and written as a whole: no migration per setting, strict validation by Pydantic. | Accepted |
| [ADR-0050](0050-instrumentation.md) | Instrumentation | OpenTelemetry, correlated JSON logs, export off by default | Instrumentation in the code stays vendor-neutral and the backend replaceable; nothing is exported by default. | Accepted |
| [ADR-0084](0084-identifiers.md) | Identifiers | UUIDv7 from one shared helper in the application; UUIDv4 where a time must not be encoded | Compact indexes on large tables, and identifiers known before anything is sent to the database. | Accepted |

## Authentication and organizations

**Principle.** Keep control of what is expensive to migrate (accounts, sessions, authorization, organizations) and make replaceable what can be bought (identity verification). What makes an application hard to grow is rarely having written its own authentication; it is a data model that allows neither several sign-in methods per account, nor several client types, nor several organizations. A provider solves none of these, and it adds a dependency that is hard to leave, since exporting password hashes is not guaranteed.

**A foundation, not one product.** Enterprise SSO, SCIM or cost at 100,000 accounts are criteria for a product that already has customers. A foundation reused by several projects is judged differently: start with zero friction (clone, run, get a working account, with no tenant, no API key and no network); write and review the authentication once for many projects; and accept that most projects never reach SAML SSO, while those that do will have the reason and the budget to plug in a provider. A foundation needs a default and a documented exit, not an open question.

**The risk is replicated.** A flaw in the authentication module exists in every project built from it, and copied code would never receive the fix. The module is therefore a versioned package with its own security test suite (ADR-0046), and only the assembly is written in-house: the primitives always come from maintained libraries.

| ID | Decision | Choice | Why | Status |
| --- | --- | --- | --- | --- |
| [ADR-0017](0017-identity.md) | Identity | In-house, one issuer among others, tested OIDC adapter | Works with no external dependency; the local password is one issuer among others, OIDC ready. | Accepted |
| [ADR-0018](0018-session-mechanism.md) | Session mechanism | Opaque sessions in Postgres; cookie (web), bearer (mobile, CLI) | Revocable sessions, one mechanism for web, mobile and CLI, whatever the sign-in method. | Accepted |
| [ADR-0019](0019-password-hashing.md) | Password hashing | argon2id (pwdlib) | Current default recommendation; standard hash format, so the library can change without migration. | Accepted |
| [ADR-0044](0044-tenancy.md) | Tenancy | Organizations from day one, personal organization at sign-up | The most expensive thing to add after the fact; costs a column today. Composite keys block cross-organization references. | Accepted |
| [ADR-0045](0045-authorization.md) | Authorization | One permission function | Permission rules live in one tested function; enriching them never touches every route. | Accepted |
| [ADR-0046](0046-authentication-module-packaging.md) | Authentication module packaging | Versioned package with its security test suite | Reused code replicates its risk, so fixes must reach every project as a dependency update. | Accepted |
| [ADR-0054](0054-organization-targeted-by-a-request.md) | Organization targeted by a request | In the URL path, resolved by one dependency | A link always designates the same thing, and no state is shared between browser tabs. | Accepted |
| [ADR-0213](0213-organization-data-cleanups.md) | What a feature holds for an organization is deleted by a cleanup the application hands over | `delete_organization` runs a list of per-feature cleanups, set at assembly, before its own tables, in one transaction | A platform module cannot import a feature, and the database cascades nothing (ADR-0044). | Proposed |
| [ADR-0070](0070-identity-lifecycle-of-an-account.md) | Identity lifecycle of an account | Recent re-authentication by available method; explicit linking, never merge by email; last sign-in method kept; recovery by verified account email; no account before its address is verified | Sensitive actions need fresh proof of identity, and accounts are never merged on a matching email. | Accepted |
| [ADR-0071](0071-deactivation-at-the-identity-provider.md) | Deactivation at the identity provider | Maximum lifetime for sessions opened through an external provider, configurable per provider; back-channel logout and SCIM as evolutions | An account disabled at the company's identity provider must lose access here within a bounded time. | Accepted |
| [ADR-0072](0072-authentication-package-boundary.md) | Authentication package boundary | Package owns accounts and authentication; caller-owned transaction; emails through the outbox; explicit extension points; deletion blocks access first | A reusable package needs a clear boundary: who owns which tables, who commits, how projects extend it. | Accepted |
| [ADR-0073](0073-proving-the-package-is-reusable.md) | Proving the package is reusable | SemVer and changelog; isolated consumer test project installing the built package, with upgrade test from the previous release | Reusability is proven by installing the built package in a separate project, not assumed. | Accepted |
| [ADR-0085](0085-rate-limiting.md) | Rate limiting | Counters in a PostgreSQL table, fixed windows, counted and committed before any answer; keys per address, account and pair; refusal when the limiter is unavailable; storage behind an interface | Limits must hold across several copies of the application, with no new service to run. | Accepted |

## Email

Email involves two separate choices: what catches emails where nothing must reach a real inbox (local development, CI), and which provider delivers real emails (staging and production). The application code sends through one `EmailSender` interface; only configuration changes between environments.

| Environment | Delivers to real inboxes | Tool |
| --- | --- | --- |
| Local development | No | ADR-0020 (Mailpit) |
| CI (unit, integration, end-to-end) | No | ADR-0020 (Mailpit) |
| Staging | Yes, restricted recipients | ADR-0041 provider, test or restricted mode |
| Production | Yes | ADR-0041 provider |

| ID | Decision | Choice | Why | Status |
| --- | --- | --- | --- | --- |
| [ADR-0020](0020-email-capture-in-dev-and-ci.md) | Email capture in dev and CI | Mailpit | Email flows are testable end to end, locally and in CI, without any external account. | Accepted |
| [ADR-0041](0041-production-email-provider.md) | Production email provider | Resend | Simple HTTP API, simulated delivery outcomes for tests, free tier for an early product. | Accepted |

## Background work

Work that must happen outside the request (sending email through the outbox of ADR-0041, data exports and large deletions of C08, imports, long language-model calls) needs a durable mechanism. Two separate questions are decided here: **what is guaranteed** (ADR-0052), independently of any tool, and **which engine provides it** (ADR-0053). Two related topics are handled elsewhere: making operations safe to repeat is a convention shared with the API (ADR-0067 to ADR-0069), and inspecting or retrying failed work belongs to the operations commands (ADR-0074).

| ID | Decision | Choice | Why | Status |
| --- | --- | --- | --- | --- |
| [ADR-0052](0052-background-work-contract.md) | Background work contract | At-least-once execution, idempotent tasks, enqueue in the business transaction | Nothing is ever lost: a task may run again, so every task must be harmless to replay; enqueue is atomic with the business write. | Accepted |
| [ADR-0053](0053-background-job-engine.md) | Background job engine | Procrastinate behind an interface; expensive multi-step tasks chained; DBOS Transact or a broker if a project needs it | Simplest model for agents, same driver as the rest, PostgreSQL only; DBOS or a broker when a project needs it. | Accepted |

## File storage

Uploaded and generated files (attachments, avatars, imports, data exports). Five decisions: whether the foundation ships file storage at all (ADR-0055), which interface and library (ADR-0056), which storage runs where (ADR-0057), which path the bytes take (ADR-0058), and how the database and the storage stay consistent (ADR-0059). The hard point is the last one: a SQL transaction cannot make an upload atomic.

| ID | Decision | Choice | Why | Status |
| --- | --- | --- | --- | --- |
| [ADR-0055](0055-file-storage-in-the-foundation.md) | File storage in the foundation | Storage interface, local and object-storage implementations, item attachments as example feature; account files (the data export) under the personal organization, served by account routes only | Every product ends up with files; one tested model avoids ad hoc storage and cross-organization leaks. | Accepted |
| [ADR-0056](0056-storage-type-protocol-and-library.md) | Storage type, protocol and library | Own FileStorage interface; obstore adapter (S3, GCS, Azure, local); boto3 in a thread as fallback | The S3 protocol is the de facto standard; obstore speaks S3, Google, Azure and local disk natively in async; provider chosen per project. | Accepted |
| [ADR-0057](0057-storage-in-development-ci-and-production.md) | Storage in development, CI and production | Local disk in dev and tests; SeaweedFS in CI for S3; check task against the real bucket | No extra service for everyday work; S3 behavior checked in CI and against the real bucket. | Accepted |
| [ADR-0058](0058-file-transfer-path.md) | File transfer path | Both modes behind one two-step protocol; through the API by default, direct upload per upload policy | The API path checks everything during the upload; direct upload is ready for large files without frontend change. | Accepted |
| [ADR-0059](0059-database-and-storage-consistency.md) | Database and storage consistency | States pending, ready, deleting; cleanup and reconciliation tasks | A transaction cannot cover storage; intermediate states and idempotent tasks make every failure recoverable. | Accepted |

## API contract

Conventions every endpoint follows, so that code written by different people or agents behaves the same.

| ID | Decision | Choice | Why | Status |
| --- | --- | --- | --- | --- |
| [ADR-0060](0060-pagination.md) | Pagination | Cursor by default, stable order with identifier tie-breaker, bounded pages, no total count; cursor strictly parsed and bound to its context; offset by exception | Fast pages that do not drift when rows are added or removed; offset kept for screens that need page numbers. | Accepted |
| [ADR-0061](0061-sorting-and-filtering.md) | Sorting and filtering | Allow-list per endpoint; `sort` is one value from a list of allowed orderings, each indexed; one typed parameter per filter; 422 on unknown fields | Only declared, indexed orderings and fields are accepted, typed in the generated client; unknown parameters fail loudly. | Accepted |
| [ADR-0062](0062-partial-updates.md) | Partial updates | PATCH with JSON Merge Patch semantics (RFC 7396): absent unchanged, null clears; no PUT | A form that sends one field never erases the others; an IETF standard every language can implement. | Accepted |
| [ADR-0063](0063-dates-time-zones-numbers.md) | Dates, time zones, numbers | Instants in RFC 3339 UTC with Z; dates as YYYY-MM-DD; local recurring times with IANA zone; decimals, money and large integers as strings | One unambiguous format per kind of value; time zones and rounding are never guessed. | Accepted |
| [ADR-0064](0064-json-field-naming.md) | JSON field naming | snake\_case on the wire, whatever the backend language | One name per field from database to screen, with no conversion layer. | Accepted |
| [ADR-0067](0067-concurrent-updates.md) | Concurrent updates | Optimistic locking: ETag and If-Match (required on human-edited resources); 412 on conflict, 428 without If-Match | Two people editing the same record must not silently overwrite each other. | Accepted |
| [ADR-0068](0068-replayed-requests.md) | Replayed requests | Idempotency-Key header: required on sensitive creations, accepted elsewhere, generated by the frontend | A retried request after a network failure must not create a second payment or a second record. | Accepted |
| [ADR-0069](0069-server-side-races.md) | Server-side races | Database constraints as last guard (409); atomic SQL updates; FOR UPDATE only for short critical sections | Application checks race with each other; only the database can guarantee uniqueness and integrity. | Accepted |
| [ADR-0083](0083-api-error-format.md) | API error format | RFC 9457 problem details; public codes with typed parameters from one registry; responses built from an allow-list; declared in OpenAPI | A standard envelope, translatable codes, and no submitted value or internal detail in a response. | Accepted, subject to the check with the generated client |

## External services

Calls the application makes to third-party services (ADR-0065), and calls third-party services make to the application (webhooks, ADR-0066).

| ID | Decision | Choice | Why | Status |
| --- | --- | --- | --- | --- |
| [ADR-0065](0065-calling-external-services.md) | Calling external services | One adapter and shared client per service; explicit timeouts; bounded retries with stamina; concurrency limit; errors translated | Third-party services are eventually slow or down; one adapter with timeouts and bounded retries keeps failures contained and testable. | Accepted |
| [ADR-0066](0066-receiving-webhooks.md) | Receiving webhooks | Signature checked on the raw body; event stored and task enqueued, 200 at once; deduplicated; order not trusted; the provider's signature scheme (written with the standard library, ADR-0217); shipped with the email provider's delivery events as first use | A webhook is untrusted input that may arrive twice or out of order; verify, store, then process in a task. | Accepted |
| [ADR-0217](0217-webhook-signature-with-the-standard-library.md) | The Standard Webhooks signature is checked with the standard library | A pure module of `core/`, held by the published vector; the Svix library, preferred by ADR-0066 rule 2, would be a new runtime dependency | The scheme is a few lines of HMAC, one check serves every provider that follows it, and the clock and the keys stay arguments. | Proposed |

## Operations

| ID | Decision | Choice | Why | Status |
| --- | --- | --- | --- | --- |
| [ADR-0211](0211-worker-entry-point.md) | The worker's entry point | The application's own `python -m app.worker`, not the library's command: the API's start-up checks, then the library's stop sequence within the shutdown timeout; Procrastinate stays behind `platform/tasks` | The library's command would start on a database that is behind or another project's. | Proposed |
| [ADR-0212](0212-conformance-response-validation.md) | Response validation in the conformance suite | Ajv (2020-12 build) compiles the schemas of the committed document and checks every response; the same validator checks an error's parameters against its code | The suite reads the document as it is, with nothing generated between it and the check. | Proposed |
| [ADR-0216](0216-conformance-process-control.md) | The conformance suite signals and starts the stack's processes through the container engine | The suite is given the engine's socket and finds a container by its Compose service name; each process-level case has a process of its own, and the wrong databases are made by a one-shot service | A stop and a refused start are seen from outside, with no database address in the suite. | Proposed |
| [ADR-0074](0074-operations-tooling.md) | Operations tooling | Command line (`argparse`, ADR-0215) through services with an explicit operator context; identified operators, launched through the host's own facility by default; audited; safe retries; resilient diagnostics | Production needs to inspect, retry and repair without hand-typed SQL that bypasses every rule. | Accepted |
| [ADR-0215](0215-operations-command-line-parser.md) | The operations commands are parsed with `argparse` | Like every other command of the base; Typer, named by ADR-0074, would be a new runtime dependency and a second way to write a command | The three existing commands use `argparse`, and `contract/commands.md` runs each as `python -m <module>`. | Proposed |
| [ADR-0077](0077-business-audit-log.md) | Business audit log | One audit\_events table (business and operations); no foreign keys to deletable rows; same transaction; allowed fields per action code; append-only by privileges (ADR-0081); pseudonymized, 12 months by default; minimal Activity page for owners | Who did what in an organization cannot be rebuilt after the fact; customers and support ask for it. | Accepted |
| [ADR-0079](0079-data-retention-and-purge.md) | Data retention and purge | One retention table (start of delay, purge condition); expiry checked on read; one batch task per category; every table declared (test); idempotency 24 h in the API contract; audit logs 12 months, justified | Data kept forever is a liability, and data deleted too early breaks things; every table declares its lifecycle. | Accepted |
| [ADR-0080](0080-startup-health-checks-and-shutdown.md) | Startup, health checks and shutdown | Asymmetric schema check (refuse if behind, warn if ahead); /healthz and /readyz; ordered shutdown with draining and nested timeouts; exec form; stalled jobs retried by a periodic task (its limits: ADR-0218) | Deployments must neither start on a mismatched database nor cut requests and tasks when stopping. | Accepted |
| [ADR-0218](0218-giving-up-a-stalled-job.md) | Giving up a stalled job | Retried by its own task's limit, 10 at most, 3 for a task that declares none; then the task ends what the job leaves behind, before the job ends as failed | A worker's death on the last attempt must not leave an email's content, an export or an audit event behind. | Proposed |
| [ADR-0219](0219-failures-an-operator-cannot-retry.md) | Failures an operator cannot retry | A task whose failed job would do nothing if it ran again declares the reason, and the retry is refused with it (amends ADR-0074) | A retried email whose content is erased was shown as succeeded with nothing sent. | Proposed |
| [ADR-0081](0081-database-roles.md) | Database roles | An owner role for migrations; a limited application role with explicit rights per table; logs purged through functions that enforce the retention | The application cannot modify a log line or alter a table, with no third role or password to manage. | Accepted |

## Frontend

| ID | Decision | Choice | Why | Status |
| --- | --- | --- | --- | --- |
| [ADR-0021](0021-frontend-language.md) | Frontend language | TypeScript (strict) | Compile-time checks, and API types carried from Pydantic to the components. | Accepted |
| [ADR-0022](0022-frontend-rendering-model.md) | Frontend rendering model | SPA (Vite + React) | Everything shipped by default is behind a login, where server rendering brings nothing. | Accepted |
| [ADR-0023](0023-frontend-routing.md) | Frontend routing | TanStack Router | Fully typed routes and search parameters; the server-rendering option stays open. | Accepted |
| [ADR-0024](0024-server-state.md) | Server state | TanStack Query | All data comes from the API; no global store is needed for server data. | Accepted |
| [ADR-0025](0025-forms.md) | Forms | react-hook-form + zod | Consistent form behavior everywhere; zod schemas drive validation. | Accepted |
| [ADR-0026](0026-styling-approach.md) | Styling approach | Tailwind CSS | Consistent scales by default, and styling local to each component. | Accepted |
| [ADR-0042](0042-component-layer.md) | Component layer | shadcn/ui | Accessible components owned by the project, not locked into a library. | Accepted |
| [ADR-0027](0027-typescript-lint-and-format.md) | TypeScript lint and format | Biome | Same logic as Ruff: one fast tool, one configuration. | Accepted |
| [ADR-0028](0028-js-package-manager.md) | JS package manager | pnpm | npm's commands, faster installs, and imports of undeclared packages fail. | Accepted |
| [ADR-0029](0029-frontend-api-client.md) | Frontend API client | Generated from OpenAPI | The contract is defined once in Pydantic; CI keeps the client in sync. | Accepted |
| [ADR-0076](0076-translation.md) | Translation | From day one; Paraglide JS (frontend), Babel/gettext (emails); English enabled, French maintained as an unreviewed draft, disabled; pseudo-locale in development | Adding translation after the fact means hunting texts across the whole code; from day one it is almost free. | Accepted |
| [ADR-0098](0098-translation-build.md) | How the frontend builds its translations | Paraglide 3 and its React adapter; a project derived at build time (enabled languages in production, French draft and pseudo-locale in development and tests); one compile command before `tsc`, tests, boundaries and hooks; Biome plugins refuse visible text in code; a lint check of the JSON catalogs | A disabled language never reaches a user, and nothing reads the typed functions before they exist. | Proposed |
| [ADR-0099](0099-security-header-values.md) | The values of the security headers and how the API serves the frontend | A strict policy from this origin only, no inline script or style; HSTS, `nosniff`, frame and referrer protection on every response; a catch-all route after every other, with reserved addresses answering 404; a looser policy on the development-only documentation pages | Every later page obeys the policy from its first line; a page that needs an exception changes the record first. | Proposed |
| [ADR-0082](0082-serving-the-frontend-in-production.md) | Serving the frontend in production | One image holds the API and the built frontend; explicit caching and routing rules; controlled reload after a deployment; frontend configuration from `GET /api/config`; end-to-end tests behind an HTTPS proxy | The single origin holds by construction and tests run what is deployed; a proxy or CDN can be added per project. | Accepted, subject to its acceptance test |

## Testing

| ID | Decision | Choice | Why | Status |
| --- | --- | --- | --- | --- |
| [ADR-0030](0030-backend-test-framework.md) | Backend test framework | pytest; requirement IDs in a `req` marker | Fixtures give every test its own database and an authenticated client. | Accepted |
| [ADR-0031](0031-test-database-isolation.md) | Test database isolation | One database per test; hybrid if measured cost requires it | Real isolation, including real commits; a hybrid only if measured cost requires it. | Accepted |
| [ADR-0032](0032-postgres-for-tests.md) | Postgres for tests | docker compose service | Same image as development; durability is turned off only on the separate test server. | Accepted |
| [ADR-0033](0033-frontend-tests.md) | Frontend tests | Vitest + Testing Library + MSW | The natural runner for a Vite project, with the same configuration. | Accepted |
| [ADR-0034](0034-end-to-end-tests.md) | End-to-end tests | Playwright (TypeScript) | Robust end-to-end tests with access to the generated client types. | Accepted |
| [ADR-0101](0101-end-to-end-stack.md) | The end-to-end stack | Caddy with its internal authority as the HTTPS proxy, in the test stack only; Playwright in its official container, in the proxy's network namespace so the address stays `https://localhost`; the suite runs in the merge queue only | A proxy that makes its own certificate needs no script and no installation; one environment on every machine and in CI. | Proposed |

## Tooling, CI/CD and license

| ID | Decision | Choice | Why | Status |
| --- | --- | --- | --- | --- |
| [ADR-0035](0035-tool-versions-and-tasks.md) | Tool versions and tasks | mise | One file and one command give the tool versions and the project commands. | Accepted |
| [ADR-0036](0036-git-hooks.md) | Git hooks | lefthook; format, lint and secrets on commit, type checks on push; tests green at the pull request | Runs the pinned tools on staged files in parallel, with no extra runtime. | Accepted |
| [ADR-0048](0048-commit-message-format.md) | Commit message format | Merge commits keeping every commit, never squash or rebase; commits and PR titles in Conventional Commits (`type(scope): what`), each commit saying why, checked by a `commit-msg` hook; branches `<type>/<ticket>-<slug>`, no attribution lines, checked by the project's own workflow; references in the description, details in versioned files; optional reports, one file in the kit's format, task ID without `:` | The owner's standard across projects, checked by CI; short messages that point to requirements, decisions and the PR report when there is one; reports are optional, CI checks only their format. | Accepted |
| [ADR-0037](0037-ci-execution-platform.md) | CI execution platform | GitHub Actions; pull-request text untrusted: `pull_request` trigger, read-only, passed through environment variables | Results on every pull request with no extra service. | Accepted |
| [ADR-0086](0086-container-engine.md) | Container engine | Docker Engine locally and in CI; Docker Desktop never required; Podman not adopted | Same engine as the CI runners, so tests behave the same locally and in CI. | Accepted |
| [ADR-0088](0088-development-platforms.md) | Development platforms | Linux; Windows through WSL 2 with the repository in the WSL file system; macOS expected to work, not tested; nothing may block either | The same system as CI and the containers, so Windows-only traps disappear without a second platform to test. | Accepted |
| [ADR-0043](0043-merge-automation-and-ci-observability.md) | Merge automation and CI observability | Mergify; parallel checks on temporary pull requests, end-to-end tests there only; one merge commit per pull request; stacks as plain branches, queued once they target `main` | Parallel pull requests from agents merge without breaking main. | Accepted; entry to the queue superseded by ADR-0093 |
| [ADR-0038](0038-dependency-updates.md) | Dependency updates | Renovate; titles in Conventional Commits (`fix(deps)`, `chore(deps)`); its descriptions keep the release notes, exempt from ADR-0048's description rules, recognized by account | Dependencies stay current with little pull-request noise. | Accepted |
| [ADR-0078](0078-automated-security-checks.md) | Automated security checks | Ruff S, Gitleaks (hook and CI), OSV-Scanner, zizmor always; Trivy if an image, CodeQL if public; all blocking, dated exceptions; actions pinned by SHA; nightly scan from first deployment | Checks nobody has to remember to run; set up once, every project inherits them from its first commit. | Accepted; secret scanner superseded by ADR-0092 |
| [ADR-0093](0093-queue-entry-and-ruleset.md) | Entry to the merge queue and rulesets of `main` | A pull request enters the queue when a person adds the label `queue`; the rules of `main` are two versioned ruleset files: no deletion or force-push for anyone; pull request, merge commit and two required checks, the queue alone exempt; merging by hand stays possible | An author cannot approve their own pull request, so a label takes the place of the review. | Accepted |
| [ADR-0092](0092-secret-scanner.md) | Secret scanner | Betterleaks, version 1 pinned exactly, in the hook and in CI; no validation against live services | The successor of Gitleaks, which no longer receives new rules; same command line, so ADR-0078's design is unchanged. | Accepted |
| [ADR-0095](0095-codeql-setup-and-merge-rule.md) | CodeQL setup and merge rule | A workflow of the repository, not GitHub's default setup; a third ruleset blocks on any alert, nobody exempt | Fork pull requests are analyzed, and the merge queue is not exempt from the rule. | Accepted |
| [ADR-0039](0039-license.md) | License | MIT | Fits reuse as a foundation for other projects. | Accepted |
| [ADR-0094](0094-accepted-dependency-licenses.md) | Accepted licenses of dependencies | Permissive licenses and MPL-2.0; a package's real license is stated in the scanner's configuration when its data is wrong, with a reason, a package name and no expiry date | A dependency under another license fails CI; a correction ignores nothing, so it is not an exception. | Accepted |
| [ADR-0097](0097-psycopg-license.md) | The database driver psycopg is accepted under the LGPL | Accept LGPL-3.0-only for `psycopg` and `psycopg-binary` only; one undated entry each in the scanner's configuration | Adding the license to the list would let any later LGPL package pass unread; asyncpg would need a second driver for sync tools | Accepted |
| [ADR-0214](0214-license-expressions-and-data-licenses.md) | How the license expression with an exception, a data license and the psycopg pool are settled | Accept `psycopg-pool` like its driver; corrections to Apache-2.0 for the twelve WebAssembly tools; a dated exception renewed for the CC-BY-4.0 data of `caniuse-lite` | The scanner refuses the expression in its list; a data license stays judged apart from software licenses. | Proposed |
| [ADR-0210](0210-repository-settings-as-code.md) | The repository settings are applied and checked by two tasks | `mise run repo:configure` brings merge settings, the label `queue`, CodeQL's default setup and the rulesets to the files, re-runnable and never deleting; `mise run repo:check` reports any difference; a ruleset is refused until the application it exempts is installed and the default branch is analyzed; an administrator's task, never CI | Each new project needs the same settings, and an administrator can change them on GitHub without touching a file. | Proposed |
| [ADR-0100](0100-production-image-build.md) | How the production image is built and scanned | Three stages from the repository root; an Alpine final stage with no Node, uv or pip; process 1 is the application in exec form; Trivy on every severity; a CI `image` job | The Debian base reports hundreds of findings with no fix, which ADR-0078's blocking policy cannot carry; the application must receive `SIGTERM` itself. | Proposed |
| [ADR-0040](0040-hosting.md) | Hosting | Deferred to each project | Depends on each project's traffic, budget and data location; the codebase stays host-agnostic. | Accepted |

## Several backends: the shared contract

What every backend must respect, and how it is proven. These records ask work of the FastAPI backend before a second backend starts; the spec is [CTR](../specs/CTR-backend-neutral-contract.md).

| ID | Decision | Choice | Why | Status |
| --- | --- | --- | --- | --- |
| [ADR-0125](0125-backend-compatibility-and-parity-policy.md) | What "compatible" means, and the parity policy | A backend is an interchangeable alternative, proven equal on what is observable (wire contract, schema, behavior, process interface, stored formats); the reference never waits; another backend declares dated gaps in a file | What a client, an operator or a host can observe is equal and proven by CI; the FastAPI backend is never blocked by a port. | Proposed |
| [ADR-0120](0120-api-contract-source-of-truth.md) | The API contract with several backends | Committed files in `contract/` (`openapi.json`, `openapi-operator.json`), produced by the reference backend (FastAPI), never edited by hand; clients generated from the files; every backend generates its own document; two blocking gates: the generated TypeScript client is identical, and `oasdiff` finds no difference | The backend stays code-first, the contract exists without any backend running, and a project that keeps one backend can still produce its contract. | Proposed |
| [ADR-0124](0124-conformance-suite.md) | The conformance suite | Black-box tests in TypeScript with Vitest, in `conformance/`, run against each backend's production image; a list of named cases, tested inside each backend, for what HTTP cannot see; fuzzing as a non-blocking job | Every derived project keeps the TypeScript toolchain, so the suite stays usable as its API regression tests. | Proposed |
| [ADR-0121](0121-database-schema-and-migrations-with-several-backends.md) | The database schema with several backends | One committed snapshot, `contract/schema.sql`; each backend migrates with its own tool; CI migrates an empty database with each backend and compares; job-engine and migration bookkeeping tables are outside the comparison | The day after a project keeps one backend, it writes its next migration with that backend's tools only; one shared SQL history would reopen accepted records. | Proposed |
| [ADR-0122](0122-authentication-across-backends.md) | The same account authentication on every backend | One specification (routes, tables, stored formats to the byte, test vectors), one black-box security suite, one implementation per language as a versioned module | Clients and rows work with any backend, and sign-up keeps its single transaction; the stated cost is one implementation per backend. | Proposed |
| [ADR-0123](0123-layout-and-ci-with-several-backends.md) | Repository layout, process interface and CI | `backend/` stays FastAPI, `backend-nest/` and `backend-rust/` beside it; `contract/` and `conformance/` at the root; one process interface (commands, settings, health, logs); a `BACKEND` setting; a short required command set per backend; full browser tests on the reference only | Nothing moves, and keeping one backend is deleting two folders. | Proposed |

## Nest.js backend

A TypeScript backend that is an interchangeable alternative to the FastAPI one. The rules every backend shares are in ADR-0120 to ADR-0125; these records keep what is specific to Nest.js. The spec is [NEST](../specs/NEST-nestjs-backend.md). Before building a slice, read the open points of [the report that added these records](../reports/2026-12-24-0342Z_none_nest-spec-documents.md): some of their statements contradict accepted records or the contract.

| ID | Decision | Choice | Why | Status |
| --- | --- | --- | --- | --- |
| [ADR-0151](0151-nodejs-backend-framework.md) | Node.js backend framework | NestJS 12 | The structured framework job offers ask for; version 12 is ESM and takes zod schemas natively. | Proposed |
| [ADR-0152](0152-nest-runtime-http-adapter-and-build.md) | Runtime, HTTP adapter, module system, build | Node.js 26 (Active LTS); Express 5 adapter; ESM; TypeScript 6 strict; SWC compiles, `tsc` checks | The framework's defaults, as ADR-0087 kept FastAPI's; Node.js 26 brings `Temporal`. | Proposed |
| [ADR-0153](0153-nest-data-access.md) | Data access | Drizzle ORM (its SQL-like builder) on `pg`, with an explicit unit of work; the transaction handle is always an argument | Nothing implicit, locking reads, configurable types; Prisma is in the middle of a rewrite. | Proposed |
| [ADR-0154](0154-nest-migrations.md) | Nest.js migrations | Plain SQL files with an up and a down part, run by dbmate | Every rule of ADR-0075 can be followed, the down part included. | Proposed |
| [ADR-0155](0155-nest-validation-and-openapi.md) | Validation and OpenAPI | zod 4 schemas on NestJS 12's `schema` option; `@nestjs/swagger` 12 writes the document, set to OpenAPI 3.1 | One validation library across the repository's TypeScript, with no wrapper package. | Proposed |
| [ADR-0156](0156-nest-authentication-package.md) | Authentication | The in-house module rewritten in TypeScript as the versioned package `packages/auth-nest/`, proven by the shared security suite | A library with its own routes and tables cannot answer the shared contract; the suite keeps the copies honest. | Proposed |
| [ADR-0157](0157-nest-background-job-engine.md) | Background job engine | pg-boss 12 behind the task interface | A PostgreSQL queue with a documented enqueue in the caller's transaction; BullMQ does not document it for PostgreSQL. | Proposed |
| [ADR-0158](0158-nest-code-organization-and-style.md) | Code organization and style | The three levels of ADR-0003 as folders, Nest modules as wiring only, rules as pure functions; boundaries checked by dependency-cruiser | The same tree and rules as the FastAPI backend; Nest modules check injection, not imports. | Proposed |
| [ADR-0159](0159-instants-decimals-and-identifiers-in-typescript.md) | Instants, dates, decimals, identifiers | `Temporal` types, decimals as strings, never `Date` or `number`; UUIDv7 from one helper | JavaScript's defaults silently lose the microseconds the contract requires. | Proposed |

## Rust backend

A Rust backend that is an interchangeable alternative to the FastAPI one. The rules every backend shares are in ADR-0120 to ADR-0125; these records keep what is specific to Rust. The spec is [RUST](../specs/RUST-rust-backend.md). Before building a slice, read the open points of [the report that added these records](../reports/2026-12-24-0430Z_none_rust-spec-documents.md): some of their statements contradict accepted records or the contract.

| ID | Decision | Choice | Why | Status |
| --- | --- | --- | --- | --- |
| [ADR-0171](0171-rust-web-framework.md) | Web framework and runtime | Axum, on Tokio and Tower | By far the most used, written by the Tokio team, and it imposes nothing the foundation already decided. | Proposed |
| [ADR-0172](0172-rust-data-access.md) | Data access | SQLx: plain SQL checked against the schema at compile time, with an explicit unit-of-work block | The schema is given, so what matters is that every statement is checked against it; the job engines share its transactions. | Proposed |
| [ADR-0173](0173-rust-migrations.md) | Rust migrations | SQLx's migration runner: plain SQL files embedded in the binary, two series, an `app migrate` command | Already in the chosen library; the same files feed Squawk and the compile-time query check. | Proposed |
| [ADR-0174](0174-rust-api-document-generation.md) | Rust API document generation | Code-first with utoipa, written in the canonical form the comparison of ADR-0120 expects | A project that keeps only Rust still needs a contract generated from its code. | Proposed |
| [ADR-0176](0176-rust-authentication-crate.md) | Authentication | A versioned workspace crate, `auth`, that reimplements the package's contract with maintained primitives, proven by the shared security suite | No Rust library provides the contract; what a library would save is the smallest part. | Proposed |
| [ADR-0177](0177-rust-background-jobs.md) | Background job engine | apalis on PostgreSQL behind the project's interface, accepted only after a proof; the project's own queue as the fallback | The ecosystem is young here: take the most used library, and trust the proof, not the documentation. | Proposed |
| [ADR-0178](0178-rust-code-organization.md) | Code organization | A Cargo workspace with one crate per module of the three levels | The compiler enforces the boundaries; no tool checks module layering inside one crate. | Proposed |
| [ADR-0179](0179-rust-error-policy-and-problem-details.md) | Error policy, problem details, validation | `Err` is always a failure; business outcomes are an enum in `Ok`; problem codes generated from the shared registry | `?` then carries failures only, which is what "raised" means in the base. | Proposed |
| [ADR-0180](0180-rust-tests.md) | Tests | cargo-nextest; one database per test, cloned from a template by the project's own fixture | Each test in its own process, with the JUnit report the case-coverage check reads; same isolation as the reference. | Proposed |
| [ADR-0181](0181-rust-toolchain-lints-and-supply-chain.md) | Toolchain, lints, dependency checks, build, image | Toolchain pinned exactly; Clippy with `pedantic` and chosen restriction lints, `unsafe` forbidden; OSV-Scanner and cargo-deny; a static binary on an empty image | Catches the usual production bugs (`unwrap` in handlers, locks held across `await`); the image follows ADR-0100's criterion. | Proposed |

## Repository with several applications

| ID | Decision | Choice | Why | Status |
| --- | --- | --- | --- | --- |
| [ADR-0102](0102-typescript-workspace-and-task-orchestration.md) | Several TypeScript applications | One repository, one pnpm workspace with a catalog, tasks by mise, CI selection by `ci_plan.py`; no orchestrator | An API change and all its consumers are one pull request, with tools the project already has; mise is the one runner that spans every language. | Proposed |
| [ADR-0103](0103-layout-with-several-applications.md) | Layout with several applications | One top-level folder per application (`backend/`, `backend-nest/`, `backend-rust/`, `frontend/`, `mobile/`, `backoffice/`), shared code in `packages/` | Nothing existing moves; boundaries are checked by tools, not by folder depth. | Proposed |
| [ADR-0104](0104-code-shared-between-applications.md) | Code shared between applications | The generated client and pure TypeScript (schemas, rules, error codes, messages, theme tokens) shared as packages; each application writes its own interface | The contract and the rules are costly to keep equal; screens are better written per platform. | Proposed |

## Backoffice

The interface operators (support, administrators) use to manage a running product, and the API it calls; the spec is [BKO](../specs/BKO-backoffice.md).

| ID | Decision | Choice | Why | Status |
| --- | --- | --- | --- | --- |
| [ADR-0113](0113-backoffice-form.md) | Backoffice form | A purpose-built application: reading is generic (every entity has a list, a detail page and an export), every change is a named operation with capability, reason and audit; through the HTTP API only | The risk of an administration tool is in the writes; reads must be complete; several backends share only HTTP. | Proposed |
| [ADR-0114](0114-backoffice-exposure.md) | Backoffice exposure | Its own address, served by a second entry point of the backend's image; the public process serves no operator route; no CORS | The most powerful routes are not served where the public can call them, and the origins are separate. | Proposed |
| [ADR-0115](0115-backoffice-interface.md) | Backoffice interface | A third application on the web application's stack, with a small resource layer of the project's own on TanStack Table; no administration framework | The frameworks expect page numbers, free sorting and generic writes, which the API contract refuses on purpose. | Proposed |
| [ADR-0116](0116-operator-identity.md) | Operator identity | Operators are a separate identity: their own tables, sessions and sign-in under `/api/operator/auth`; a second factor always; never an account | Isolation by construction instead of rules written once per backend; the accepted authentication records do not change. | Proposed |
| [ADR-0117](0117-operator-permissions-and-audit.md) | Operator permissions and audit | Named capabilities grouped into a few operator roles in code, checked by `can()`; safeguards on dangerous operations; reads of personal data recorded as access events | Least privilege with no matrix to administer, and an answer to "who looked at this account". | Proposed |
| [ADR-0118](0118-acting-as-an-account.md) | Acting as an account | Not built; read-only operator screens show an account's situation and data; a read-only "view as" is designed for projects | No path by which an operator's request counts as the account's. | Proposed |
| [ADR-0119](0119-runtime-settings.md) | Runtime settings | A typed `runtime_settings` table for operational switches (maintenance, announcement), changed through an audited operation, read through a short cache | A switch takes effect in seconds, with a trace, and no new service. | Proposed |
| [ADR-0190](0190-operator-api-contract.md) | Operator API contract | A surface of its own under `/api/operator` with its own OpenAPI document; uniform reads by resource; one named operation per change | Responses written for operators, and a border a test can check from outside. | Proposed |
| [ADR-0191](0191-backoffice-discovery.md) | How the backoffice knows what the backend supports | The OpenAPI document at build time; a manifest endpoint and the operator's capabilities at run time; `available_operations` on each record | One built backoffice serves every backend and every derived project; a missing module is hidden, not broken. | Proposed |

## Mobile application

The Android and iOS application beside the web application, and what it asks of the API; the spec is [MOB](../specs/MOB-mobile-app.md).

| ID | Decision | Choice | Why | Status |
| --- | --- | --- | --- | --- |
| [ADR-0138](0138-mobile-application-framework.md) | Mobile application framework | React Native with Expo; native projects generated by prebuild; development builds, never Expo Go | The web's TypeScript and generated client are reused, one skill set covers web and mobile, and no Mac is needed. | Proposed |
| [ADR-0105](0105-mobile-navigation.md) | Mobile navigation | Expo Router, file-based routes | Screens are found as pages are on the web, and it is the router Expo maintains first. | Proposed |
| [ADR-0106](0106-mobile-styling-and-components.md) | Mobile styling and components | Tailwind classes compiled for native by Uniwind (free edition), components copied from React Native Reusables; one theme file shared with the web; subject to a check on a real build | The same vocabulary, theme and ownership of components as the web. The least certain mobile record. | Proposed |
| [ADR-0107](0107-mobile-sessions.md) | Mobile sessions and sign-in | Sibling bearer routes, answering `404` unless turned on; one long-lived revocable token in the device's secure storage; provider sign-in through the backend with a single-use code | An explicit, typed, switchable issuance path; still the opaque session of ADR-0018, with its lifetimes, rotation and Origin check changed for bearer; one OIDC implementation per backend. | Proposed |
| [ADR-0108](0108-mobile-translation.md) | Mobile translation | Paraglide JS as on the web, compiled by its command line, with a plural-rules polyfill; subject to a check | One message format and one set of checks across the repository. | Proposed |
| [ADR-0109](0109-mobile-tests-and-lint.md) | Mobile tests and lint | Jest with React Native Testing Library; Maestro on an Android emulator; Biome | What Expo documents, and the closest the platform allows to the web's tools. | Proposed |
| [ADR-0110](0110-mobile-builds-and-distribution.md) | Mobile builds and distribution | Android built locally and in CI with no account; signing, iOS builds, stores and over-the-air updates left to each project, with a build service as the documented path | The foundation proves what needs no account and no Mac, and writes down the rest. | Proposed |
| [ADR-0111](0111-api-compatibility-with-installed-applications.md) | API compatibility with installed applications | Additive changes only; a minimum supported version announced by `GET /api/config` and enforced (`403 app_update_required`); a blocking update screen; the schema of every supported release compared in CI | An installed application cannot be redeployed; one API to maintain in each backend. | Proposed |
| [ADR-0112](0112-ads-in-the-mobile-application.md) | Ads in the mobile application | Designed, not built: one module behind an interface, switched by the API, consent before any request | Linking an ad SDK brings store declarations even when no ad is shown. | Proposed |
| [ADR-0130](0130-web-and-mobile-interfaces.md) | One universal application, or two | Two applications: the Vite web application stays, the Expo application beside it, logic shared as packages | The accepted web decisions stay; the universal tools are stalled, alpha or pre-1.0. | Proposed |
| [ADR-0131](0131-mobile-application-in-the-foundation.md) | Part of the foundation, or an add-on | In the foundation, kept green by CI, removable by a list of deletions that a scheduled CI job applies | Code that no pipeline builds is broken within months. | Proposed |
| [ADR-0132](0132-push-notifications.md) | Push notifications | Designed, not built: device registrations tied to sessions, sending behind an interface | Sending needs Google and Apple accounts the foundation cannot have; the contract is fixed once for three backends. | Proposed |
| [ADR-0133](0133-offline-behavior-and-caching.md) | Offline behavior and caching | Online first: TanStack Query cache in memory, clear offline states, no write while offline | Correct, stores nothing personal, and blocks no richer option. | Proposed |
| [ADR-0134](0134-mobile-crash-reporting-and-observability.md) | Crash reporting and observability | A small reporting interface with a no-op implementation; a request identifier on every call; Sentry as the documented path for projects | Nothing leaves the device by default, as nothing leaves the server; OpenTelemetry is not usable on React Native. | Proposed |
| [ADR-0135](0135-deep-links.md) | Deep links | Verified HTTPS links; association files served by the backend from configuration; a private scheme in the `development` and `e2e` builds only | No other application can receive a verified link. | Proposed |
| [ADR-0136](0136-mobile-security-baseline.md) | Mobile security baseline | OWASP MASVS baseline built and checked; no certificate pinning, root detection, attestation or biometric lock by default | The baseline protects everyone; the rest can lock out legitimate people. | Proposed |
| [ADR-0137](0137-desktop-later.md) | Desktop, later | Nothing built now; later, a shell around the web application (Tauri 2 by default, Electron as the alternative) | The web interface is the desktop interface. | Proposed |
