# docs(specs): propose the Rust backend

- **Task ID:** 2026-12-24-0430Z_none_rust-spec-documents
- **Spec / slice:** docs/specs/RUST-rust-backend.md, the spec itself (no slice)
- **Ticket:** none
- **PR:** none yet · Stack: 1 of 86 on docs/rust-spec-documents, base main
- **Feature flag:** none

## Context
The foundation is meant to offer a Rust backend that a project can pick instead of the FastAPI one. This change adds the spec of that backend, a draft, and its ten decision records, all Proposed: ADR-0171 to ADR-0174 and ADR-0176 to ADR-0181. The index of the decision records lists them in a section of their own and no longer holds their numbers for records kept elsewhere. Nothing is built, and no existing record or spec is edited. Some statements of the proposed texts contradict accepted records or the contract; the report lists them by slice, and the index links to it, so that they are settled before the code that depends on them.

## Decisions made during the work
- To confirm: the texts stay as drafted, even where the review found them wrong; the faults are listed under "Open points".
  The index asks to read that list before building a slice. Alternative: correct the records now. Recorded in the agent-log.
- To confirm: the "Consolidation notes" sections are kept.
  They cite rulings of `RECONCILIATION.md`, a file that is not in the repository, as each of them now says. Alternative: remove them; no decision would change. Recorded in the agent-log.
- To confirm: some lines differ from the drafts, to cite no project stage and no document kept outside the repository.
  In the spec, numbered stages were removed or became "once the example feature (`items`) exists" and "during the base's first steps", and the four storage proofs are written out in the test plan. ADR-0171, ADR-0173, ADR-0174, ADR-0176, ADR-0177 and ADR-0181 changed the same way, a line or a few each. Recorded in the agent-log.
- To confirm: the older documents that call the Rust spec or records "proposed separately" are not edited; one sentence of the index says they were written earlier. Alternative: correct each of them. Recorded in the agent-log.
- To confirm: the spec keeps its sentence on "the owner's employability" ("Honest cost, and when to pick this backend"), a personal remark. Alternative: remove it before the merge; no decision depends on it.
- To confirm: the open questions of the spec (RUST-Q1 to RUST-Q13) keep the default answers written in its table; none is answered here.
  RUST-Q4, RUST-Q5 and RUST-Q8 were already answered in the contract spec, by CTR-Q2, CTR-Q13 and CTR-Q5.

## Open points
Statements about how Axum, hyper, SQLx, Tokio and the other crates behave were not tested; "to check" marks the points that rest on one.

These come first, because code built as written could pass every planned check:
- **RUST-S0b, ADR-0179: error messages reach the logs.** The record logs the whole chain of causes. `contract/settings.md` allows an exception's type and frames, never its message, which can hold a submitted value. Recommended: log types, SQLSTATE, constraint name and frames; extend the marker test (RUST-R25) to a database failure, a panic, an invalid setting and a provider's callback.
- **RUST-S1c, ADR-0176 rule 2: a disconnect can defeat the memory limit of password hashing.** The text does not say who holds the semaphore's permit. If the request holds it, a client that hangs up frees it while the hash still runs. Recommended: the permit moves into the blocking work, or a dedicated pool, with a test that disconnects during a hash.
- **RUST-S2, ADR-0171: the client's address can be forged.** Neither this record nor ADR-0085 says which entry of the forwarded header counts; behind a proxy that appends, the first one is the client's own. Recommended: the last entry that is not a trusted proxy, with a test.
- **RUST-S1b and S1c, ADR-0172: the session is not re-read inside the block by the reference,** although the record says so (ADR-0009 asks for it; the code re-reads the membership only). No case covers a session revoked between two blocks. Recommended: a guard the block requires, and that case. The proofs that need a session or a membership cannot run before those tables exist.
- **RUST-S1b, ADR-0172 and ADR-0179: a refusal returned after a write is committed.** One record commits every returned outcome, the other rolls back "when the service says so" without a way to say it; the reference has one (`RollBack`). To check: whether SQLx reports a `COMMIT` that PostgreSQL turned into a rollback.
- **RUST-S1a, ADR-0172 and ADR-0177: a job can be enqueued outside the business transaction.** A plain connection from the pool satisfies the type, so the compile-fail test proves less than the text claims. Recommended: a type only the block can build. The block is planned in S1b, after the slice that must prove this; its minimum belongs in S1a.
- **RUST-S1b, S3: nothing asks to escape values in HTML emails.** The reference escapes each one. An organization's name could otherwise put a link in an invitation. Recommended: a rule and a test.
- **RUST-S0b, ADR-0171: timeouts may be set and never applied.** `axum::serve` does not expose the server builder that the header-read and keep-alive timeouts need (to check). Recommended: hyper's builder with the same shutdown order, and a test of each timeout on a socket.
- **RUST-S0b, ADR-0173 rules 5 and 6: `CONCURRENTLY` files run without timeouts.** `SET LOCAL` has no effect outside a transaction. To check: whether SQLx sends a file of several statements in a form PostgreSQL accepts for `CONCURRENTLY`.
- **RUST-S0b, RUST-D17: logs go to standard output,** while `contract/settings.md` asks for standard error. The level names (`WARNING`, `CRITICAL`) need a mapping.
- **RUST-S4: a request dropped by a disconnect between two blocks** could leave its idempotency key in progress for good. No current route claims a key across two blocks.

To settle before or in the slice named:
- RUST-S0b, before it starts:
  - The end-to-end stack runs `alembic`, `chown` and a `python -c` health check inside the backend's image, its database addresses use a SQLAlchemy form, and its "database behind the code" is prepared in Alembic's own table. A Rust image cannot start in it, and no slice owns the change.
  - `contract/commands.md` fixes the executable `python` and its arguments (`-m app.serve`, `-m alembic upgrade heads`) for every image; the spec plans subcommands and leaves only the name open. Either the contract takes neutral names, or the binary accepts these arguments.
  - Gaps name cases, operations and tables; the schema snapshot also holds functions, which no gap can declare.
- RUST-S0b:
  - ADR-0179 rule 6 answers `409` for every known constraint; ADR-0069 asks for `422` when a client's reference does not exist (first case in S5).
  - The spec and ADR-0123 give `BACKEND` different lists of tasks. The pool settings of the contract (size plus overflow, no idle lifetime) are not mapped by ADR-0172.
  - ADR-0181 omits `wildcard_enum_match_arm`, which ADR-0179 relies on, and gives licenses to cargo-deny while the existing scan also checks them.
- RUST-S1b and S1c: ADR-0178 lets only `app` and `platform/operators` use `auth`, but accounts, organizations and workflows need it, and the boundary test does not name that rule. How the block in `core` receives its session check is not described.
- RUST-S1a: ADR-0177 adds a side table that the list of private objects does not allow, and places `graphile_worker` before the project's own queue in one passage only.
- RUST-S1c: the CSRF check is a per-route layer in ADR-0171; `CONF-SESSION-001` expects it on unknown addresses too. The sign-in with a seeded account needs `items`, which arrives in S4.
- RUST-S3: the block locks the membership first; ADR-0069 asks for the organization first when memberships change. Idempotency keys and pagination are needed here and planned in S4.
- RUST-S7: `storage_check` is a required command of `contract/commands.md`, missing from RUST-D32.
- RUST-S9: `Sec-Fetch-Site` is asked on every request, health and pages included; ADR-0114 limits it to the operator API. The host check sits outside the security headers, so a refused host would get none. `contract/stored-formats.md` stores `job_id` as a number, while `contract/behavior-cases.md` makes it opaque text.
- Any slice: ADR-0180's example names `CASE-AUTH-012` for idle expiry, which is another case; the module form of identifiers is not found by a search for the exact form ADR-0030 asks for.

In the index, the sentence on held numbers is also changed by the proposals of the mobile application and of the Nest.js backend: each one merged after the first has a small conflict to resolve there. The index gives 0215 as the next free number, which is taken; it was so before this change and is left as it is.

## How to check
- `git diff --stat main...HEAD` lists the spec, ten records, the index and this report, and nothing else.
- `grep -L "Status:\*\* Proposed" docs/adr/01[78]*-rust-*.md` prints nothing.
- `cd scripts && uv run --locked python -m repo_checks.record_numbers ../docs/adr` accepts the numbers.
- The section "Rust backend" of `docs/adr/README.md` has one row per record, each opening its file.

## Verification
The fast check passed: lint, types, unit, frontend and database tests, migrations, schema, secret scan, record numbers, conformance and the end-to-end smoke test; only this paragraph was written after it. Its last line: "every job of the fast check passed; left to GitHub's CI: dependencies,services,compatibility,image,image-scan,e2e (the smoke test ran)". The whole end-to-end suite was therefore not run.
No test was written: the change holds documents only, so the red-test gate did not apply.
Review: four reviews (correctness, design, risk, and a general one), then an arbiter. Correctness raised six blocking findings and risk eight; design raised none. The arbiter accepted twelve of the fourteen, on condition that they are recorded above, and downgraded two: the type of `job_id`, a conflict between two existing contract files, and the request dropped between two blocks, which no current route can meet. It rejected none of the fourteen. One fault of the import was corrected: references to outside documents that did not say so.
General review: done
Size: 1,265 added lines before this report, all documents copied from one proposal, which is why it is well above 400.
