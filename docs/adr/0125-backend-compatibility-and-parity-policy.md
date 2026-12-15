# ADR-0125: What "compatible" means for a backend, and the parity policy: equal on what is observable, the reference never waits, dated gaps

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Backend
- **Priority:** P1 (it sets what every other backend costs, for as long as it is offered; the owner must really decide)
- **Related:** the frame for ADR-0120 (API contract), ADR-0121 (schema), ADR-0122 (authentication), ADR-0123 (layout and process interface) and ADR-0124 (conformance suite). Applies to the Nest.js backend (ADR-0151 and following) and to the Rust backend (ADR-0171 and following) alike; those records and the two backends' specs are proposed separately

**What is decided.** The scaffold offers several backends; a project keeps one. This record says what "compatible with the scaffold" means for a backend: what must be equal to the reference and how each equality is proven, what may differ, what holds for stored data, and what happens when the reference moves faster than another backend.

Three words. *Reference backend*: FastAPI, whose code produces the contract files. *Gap*: something of the contract a backend does not do yet, declared in a file with an end date. *Derived project*: a project started from the scaffold, which keeps one backend.

## What a second backend is

| Option | Pros | Cons |
| --- | --- | --- |
| **An interchangeable alternative in the same repository, proven equal on what is observable: wire contract, logical schema, behavior, process interface; internals free (chosen)** | A project picks one backend and every frontend works unchanged; the proof is run by CI, not claimed; each backend uses the idiomatic tools of its language | Every change to the contract or the schema is written once per backend; the scaffold's CI grows; the reference must first be restated in a language-neutral form (the spec CTR) |
| The same, in a separate repository that imports the contract | The base repository stays small; each backend has its own release rhythm | The contract, the schema and the suite become a versioned dependency between repositories; a contract change can no longer be one commit (the reason for ADR-0001); drift is found late |
| A line-by-line port: the same tables for everything including the queue, the same file layout, the same library concepts | One mental model | Not possible: the queue's tables are the engine's own (ADR-0053), the migration bookkeeping is the tool's; forcing Python shapes on another language gives code no developer of that language would defend |
| A companion service next to FastAPI, for hot paths only | Small; uses each language where it pays | A different goal: two backends to run in one project, with dual writes and shared sessions; a project may still do it later |

**Justification.** A project picks one backend. What a frontend, a mobile application, an operator or a host can observe must then be the same; what they cannot observe may differ. The line is drawn by what is observable, and each side of it has a proof.

## What must be equal, and the proof of each

| Level | What is equal | Proof |
| --- | --- | --- |
| 1. Wire contract | Paths, methods, parameters, bodies, status codes, headers, cookies, problem codes and their parameters, operation identifiers and schema names, for the public API and the operator API | Two blocking gates after normalization: the TypeScript client generated from the backend's document is identical to the one generated from the committed file, and `oasdiff` reports no difference (ADR-0120) |
| 2. Logical schema | Every table of the contract schema: columns, types, defaults, constraints and indexes with their names, functions, the rights of the roles | An empty database migrated by the backend is compared with `contract/schema.sql` (ADR-0121) |
| 3. Behavior | The guarantees the records promise: the contract rules of ADR-0060 to ADR-0069 and ADR-0083, the security suite of ADR-0046, the proofs each step of the work must give, from the empty shell to production readiness | The conformance suite (`CONF-` cases) against the backend's production image, and one test per `CASE-` in the backend's own tests (ADR-0124) |
| 4. Process interface | Environment variable names, the required commands, health addresses, shutdown order, log keys, the serving rules of the web application | `contract/settings.md` and `contract/commands.md`, a settings test in each backend, and the suite, which starts every backend from one environment file (ADR-0123) |
| 5. Stored formats | Password hashes, token hashes, email normalization, status values, JSONB shapes, audit codes | `contract/stored-formats.md` and the vectors of `contract/auth-vectors.json`, read by a unit test in each backend (ADR-0122) |

## What may differ (the documented differences)

| Item | Why it may differ |
| --- | --- |
| The job engine's objects and the migration bookkeeping tables | They belong to each backend's engine and migration tool; listed in `contract/schema-exclusions/<backend>.txt` (ADR-0121) |
| Values nobody but the backend reads: the content of a cursor, an `ETag`, the fingerprint of an idempotent request, the rate-limit key | Clients treat them as opaque (ADR-0060, ADR-0067, ADR-0068, ADR-0085); only their behavior is contract |
| How many errors a `422` lists for a body with a shape error | At least one; every violated constraint for a well-shaped body (ADR-0120, rule 7) |
| Free text: the `title` of a problem, log messages, descriptions in the OpenAPI document | For developers only; clients compare `code` (ADR-0083) |
| The layout of emails | Texts are shared; the layout template is per backend (ADR-0123, rule 4) |
| The operations command line beyond the required set | The operator API is the complete operations surface (ADR-0123, rule 2) |
| Developer pages (`/docs`, `/redoc`), telemetry span names, the backoffice modules a backend ships beyond the minimum | Not read by any client; the manifest announces the modules (ADR-0191) |
| Performance, memory, start-up time, image size | Not part of the contract |

A difference not in this list is a defect. Adding a line here is a reviewed change to this record's successor or to `docs/backends.md`, which carries the list for readers.

## Stored data

Both statements hold.

- **The formats of durable values are shared and proven by vectors.** A row of a contract table written by one backend is readable by another: password hashes (PHC strings), token and session hashes, JSONB documents, enumerated values. It costs a page of rules and one unit test per backend, plus one test where a non-reference backend signs in an account created by the reference's seed.
- **Changing backend on a database that has data is possible for the contract schema, but it is not a supported or tested feature.** What it would take is written once in `docs/starting-a-project.md` (ADR-0121, rule 12). In-flight items are lost: queued jobs, cursors already handed out, idempotency keys in progress. The job engine's tables are never portable.

## When the reference moves first

| Option | Pros | Cons |
| --- | --- | --- |
| **The reference never waits; another backend declares a dated gap (chosen)** | The FastAPI backend, which is being built, is never blocked by a port; a gap is visible, scoped and expires, as an exception of ADR-0078 does; a backend may be built slice by slice behind the reference | For a while a backend is behind; someone must close each gap before its date |
| Every contract change is green on every backend in the same pull request | No gap, ever; the pull request shows the full cost of a change | Each feature costs three implementations before it merges; the reference slows to the speed of its slowest backend; a backend under construction cannot exist in the repository |
| A route not yet on every backend stays behind a release flag that is off, on every backend | Clients never see a route that one backend lacks | The reference's features wait, unreleased, for the slowest backend: the same cost as the second option, hidden behind a flag |
| No rule | Nothing to maintain | Backends drift silently, which is what the proofs exist to prevent |

**Rules.**

1. **The reference is the reference.** Where the contract files and a record disagree with another backend's code, that code is wrong. A change starts in the FastAPI code, the files and clients are regenerated, the cases are added (ADR-0120, rule 10).
2. **A gap is one entry in `backend-<name>/conformance-gaps.toml`:** the case identifier (`CONF-…`, `CASE-…`), the operation or the table, a reason, and the first day it no longer holds.
3. **Every comparison reads the gap file.** Before both document gates (identical client and oasdiff), the operations a backend lists in its gap file are left out on both sides, the committed document and the backend's (a backend with fewer modules generates a smaller document); the schema comparison ignores a declared table; the conformance run skips a declared case; the `CASE-` coverage check accepts a declared one. Each fails on an undeclared difference and on an expired date.
4. **`docs/backends.md` shows a parity table per backend,** generated from the gap files, with the list of documented differences above. The README links to it. A check keeps it fresh.
5. **The operator API follows the same rule.** The manifest (ADR-0191) announces the modules a backend has; a missing module is also a declared gap. Minimum for any backend that offers the backoffice: sign-in, operators, accounts, health. The read route `GET /api/operator/audit-events` comes with the operator operation frame and is never a gap, because the conformance suite needs it (ADR-0124); only the audit explorer screen is a later module. Before a backend has any operator module, the conformance cases that need the operator helpers (the create-operator command, that read route) are declared gaps until its operator slice.
6. **Offered or not.** A backend with a gap older than its end date is not offered as a choice in `docs/starting-a-project.md`. A gap whose date is moved is a reviewed change, like any exception.
7. **Mobile and backoffice routes** reach Nest.js and Rust as their last slices, as declared gaps until then: a project that needs mobile or the backoffice on such a backend waits for those slices.
8. **This applies to Nest.js and to Rust alike.**

## What a derived project does when it keeps one backend

- It follows the steps of `docs/starting-a-project.md` (ADR-0123, rule 10): choose the backend, delete the others, set `BACKEND`.
- The kept backend becomes the generator of `contract/openapi.json`, `contract/openapi-operator.json` and `contract/schema.sql`. This works because every backend is code-first and can generate its document (ADR-0120, rule 5).
- The comparison jobs, the gap files and `docs/backends.md` disappear with nothing to compare. If the kept backend still had open gaps, they become the project's own list of missing features.
- The conformance suite stays, as the project's API regression suite; `contract/` stays, as the description of its API.
- Parity is the scaffold's concern, never a derived project's.

## Honest cost

- **For the scaffold:** every contract feature is written once per backend, for as long as a backend is offered, plus the conformance suite and the contract files. Authentication is the largest part (ADR-0122). The gap rule keeps this from blocking the reference; it does not keep it from costing.
- **For a project:** none of it. It carries one backend, one migration tool, one authentication module.
- **For a project that picks a newer backend:** it may start with declared gaps, and each backend's spec says for which projects it is the right pick.
- **The question only the owner can answer:** are three backends meant to stay at parity for good, or are Nest.js and Rust "offered when green"? The default here is the second: the scaffold promises parity only where `docs/backends.md` shows it, and stops offering a backend that stays behind.

**Discussion.**

- **Why not strict parity, which is simpler to state.** It is the right rule once all backends exist and move little. Today the reference is still being built, step by step; strict parity would make every step three times longer, or forbid the other backends from entering the repository before they are complete. The owner can switch to strict parity later by setting every gap date to "today": the mechanism stays.
- **The risk of dated gaps** is that dates are moved again and again. Rule 6 makes that visible (a reviewed change) and gives it a consequence (not offered).
- **Why the documented differences are a closed list.** An "equivalent" backend invites a list of accepted differences that grows. A short list in one place, reviewed, is what keeps "interchangeable" true.

**Depends on:** ADR-0001, ADR-0006, ADR-0011, ADR-0029, ADR-0046, ADR-0053, ADR-0074, ADR-0078, ADR-0081, ADR-0083, ADR-0103, ADR-0120, ADR-0121, ADR-0122, ADR-0123, ADR-0124, ADR-0191.

## Sources

Checked on 2026-12-14.

- [The Twelve-Factor App, backing services and config](https://12factor.net/)
- [OpenAPI Initiative, best practices: design-first and code-first](https://learn.openapis.org/best-practices.html)
- [RealWorld: many backends behind one specification and one test suite](https://github.com/realworld-apps/realworld)
- The proofs themselves are sourced in ADR-0120, ADR-0121 and ADR-0124.
