# ADR-0124: The conformance suite: black-box tests in TypeScript with Vitest, in `conformance/`, run against every backend's production image; and a list of named cases for what HTTP cannot see

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Testing
- **Priority:** P1 (it is what makes "interchangeable" a proof and not a claim, and the largest new piece of work several backends bring)
- **Related:** the behavior proof of ADR-0120 and ADR-0125. It takes over, in a form every backend can run, the HTTP-observable part of the security suite of ADR-0046 (ADR-0122) and the generic non-member test of ADR-0054. Complements ADR-0030 (pytest, the `req` marker) and ADR-0034 (Playwright), which stay as written

**What is decided.** ADR-0120 proves that two backends declare the same API. This record decides how they are proven to behave the same: what the tests may touch, in which language they are written, where they live, against what they run, how cases are named, and what happens to the checks that cannot be made from outside (a commit that fails, a secret in a log).

The reference's own tests cannot do it as they are: they are pytest tests that call the FastAPI application in process, use Python fixtures and reach into the database through SQLAlchemy (ADR-0030, ADR-0031).

Three records cited here are proposed separately: ADR-0107 (mobile sessions and their bearer routes), ADR-0111 (API compatibility with installed applications, the version gate) and ADR-0135 (deep links and their `/.well-known/` routes).

## Three kinds of proof, by what each can see

| Kind | Sees | Example | Where it runs | Identifier |
| --- | --- | --- | --- | --- |
| A. Black-box | Requests and responses, emails in the mail catcher, the mock identity provider, the required commands | Sign-up to sign-in; a cookie request with a bogus bearer header is still checked for CSRF; two simultaneous requests with one idempotency key create once; a non-member gets `404` on every organization route | One suite, written once, run against each backend | `CONF-<AREA>-NNN` |
| B. Named cases | What needs an injected fault or a look inside the process | A failing commit gives an error, not `200`; rollback leaves no job; no transaction open during an external call; a refused attempt does not call the hash function; no token in a log or a span | Each backend's own test framework, one test per case | `CASE-<AREA>-NNN` |
| C. Fuzzing from the document | That no input makes the server answer `5xx` or a body outside its schema | Random valid and invalid requests for every operation | A generic tool, run against each backend | none |

## Kind A: the language and the runner

| Option | Pros | Cons |
| --- | --- | --- |
| **TypeScript with Vitest, in `conformance/` at the repository root, a member of the pnpm workspace, calling the API through the generated client and plain `fetch` (chosen)** | Every derived project keeps the TypeScript toolchain whichever backend it picked, since it always has a frontend, so the suite stays usable after the other backends are deleted; typed by the generated client: a contract change breaks the suite at compile time; Vitest is already the repository's TypeScript unit runner, and no browser is involved; the stack helpers (mail catcher, mock OIDC provider) are shared with `e2e/`; concurrency is plain `Promise.all` | The HTTP-observable security tests of the Python package are written in TypeScript, not moved; the suite is written in the language of one of the backends under test, which the black-box rule keeps harmless; people who know only Python or Rust read tests in another language |
| TypeScript on Playwright's test runner, without a browser, beside `e2e/` | Reuses the end-to-end project's fixtures and stack start-up as they are | A browser test runner for tests with no browser; its container carries three browsers the suite does not need; two purposes mixed in one tool's configuration. Its real benefit, the shared stack and helpers, is kept by the chosen option |
| Python with pytest and httpx, in `contract/conformance/` | The language of the reference backend; the security suite of ADR-0046 would move with little change; loops and concurrency are easy | A Nest.js-only or Rust-only project would keep Python and uv for its API tests only; the stack start-up and the mail helpers would exist twice (pytest and Playwright). Its reason holds for TypeScript too |
| Hurl (plain-text HTTP files, one binary; what RealWorld uses) | Truly language-neutral; very readable for one request and one assertion | Weak where this suite is hard: concurrent requests, reading an email and following its link, loops over every route of the document, polling, shared set-up. Stays the alternative only if the suite turns out mostly linear |
| Generated tests only (Schemathesis, from the document) | Finds server errors and schema violations with no test to write | Does not know the business rules; it is kind C, a complement, as ADR-0030 already says |
| Each backend re-implements the reference's tests in its own framework | Idiomatic everywhere | Three copies of every test, which drift; tests written twice from two readings of a rule prove two readings |

**Justification.** The suite outlives the choice of a backend: a derived project keeps it as its API regression tests, so it must be written in the one toolchain every derived project is sure to have. The suite's hard part is not sending requests but the environment: a real server process, a real worker, real emails, a proxy. The end-to-end stack already builds that; the suite reuses it and adds test files, not infrastructure.

**Rules for kind A.**

1. **Black-box.** The suite uses only what an outside party can: HTTP requests to the application and to the backoffice address, the mail catcher's HTTP API (ADR-0020), the mock identity provider of ADR-0017, and the commands of `contract/commands.md` run in the backend's container (seed, create an operator, run a periodic task now). It never opens a database connection and never imports backend code; a boundary rule of the workspace checks the second. A guarantee that needs more than this is a `CASE-` (kind B), not a conformance test. Letting the suite read the shared tables through a read-only role was considered and not taken: what it would assert with SQL (a session row holds no token, a job row is absent after a rollback, the rights of ADR-0081) is a `CASE-` in each backend, and the helpers of rule 8 replace its main use, the audit events.
2. **The target is the production image**, in production settings, behind the HTTPS proxy of the end-to-end stack, with PostgreSQL, the worker, the mail catcher and the mock provider (and SeaweedFS where a case needs S3, ADR-0057). The stack takes one parameter: which backend's image. Its settings come from `contract/conformance.env`, which every backend honors: lifetimes of seconds (session idle and absolute expiry, links, the re-authentication window), small rate-limit windows, every release flag on (ADR-0089), the bearer routes on (ADR-0107), and a fixed TOTP secret that every backend accepts for the operator the suite creates. A backend refuses to start in production with that setting (start-up check). *(Read through BKO-D43 of the [BKO spec](../specs/BKO-backoffice.md): production refuses the fixed secret, so `contract/conformance.env` never holds it, a `development` process of the stack does.)*
3. **One request wrapper validates every response against the committed document:** the status is declared for the operation, the body is valid for its schema, an error is `application/problem+json` with a code of `contract/problem-codes.json`. This closes the gap a document comparison leaves (a handler that contradicts its own declaration). Raw `fetch` remains for malformed input.
4. **Organized by contract area**, one folder each: `auth/` (the security suite, ADR-0122), `organizations/`, `items/` (pagination, sorting, merge patch, `ETag` and `If-Match`, `Idempotency-Key` under concurrency), `files/`, `errors/` (the table of invalid inputs and their codes), `config/`, `serving/`, `process/`, `webhooks/`, `mobile/`, `operator/`. Each test's title starts with its identifier, so one search finds the rule, the test and the code together.
5. **Identifiers, two families, never renumbered.** `CONF-<AREA>-NNN` names a case of this suite, run once against every backend. `CASE-<AREA>-NNN` names a case HTTP cannot see. Both are listed in `contract/behavior-cases.md` with one sentence stating the guarantee and the record, or the proof of a step of the work, it comes from; a `CASE-` also says why it cannot be black-box. **The areas are a closed list**, shared by both families; adding one is a change to this record:

   | Area | Covers |
   | --- | --- |
   | `AUTH` | Sign-up, sign-in, passwords, links, OIDC, rate limits of authentication |
   | `SESSION` | Cookie and bearer transport, CSRF, expiry, rotation, revocation |
   | `ORG` | Organizations, memberships, the non-member rule |
   | `ITEMS` | The example feature |
   | `FILES` | File transfer and storage states |
   | `ERR` | The error format and validation |
   | `LIST` | Pagination, sort, filters |
   | `CONC` | `ETag` and `If-Match`, `Idempotency-Key`, server-side races |
   | `STATIC` | Serving the built applications, security headers, the `/.well-known/` routes |
   | `EMAIL` | Emails read in the mail catcher |
   | `MOBILE` | Bearer issuance, the version gate, the provider exchange |
   | `OPS` | The operator API |
   | `PRIV` | Privacy: deletion, export, retention, no secret in logs or spans |
   | `CONFIG` | `GET /api/config`, settings |
   | `PROC` | Health, start-up refusals, shutdown, commands |
   | `JOBS` | Background work: atomic enqueue, retry, stalled jobs |
   | `TXN` | Transactions: commit before the response, no external call inside one |
   | `DB` | Database rights, constraints as last guard, stored-format vectors |
   | `HOOKS` | Receiving webhooks |
6. **Generic tests read the committed document**, so a new route is covered without a new test: the non-member test walks every `/api/orgs/{organization_id}/…` route (ADR-0054); another checks that every declared error status of every route is a problem document with a listed code. For the operator document: every route without a session (`401`), with a role lacking the capability (`403`), without the same-origin header, on the public address (`404`); every operation without a reason (`422`), with its audit event present, and one effect per `Idempotency-Key` (ADR-0190). The suite also compares each backend's operator manifest (ADR-0191) with the `x-operator-capability` and `x-operator-operation` extensions of the committed `contract/openapi-operator.json`, because the identical-client gate of ADR-0120 does not see extensions.
7. **What is not in the document is tested directly:** the two `/.well-known/` routes (ADR-0135), the static file, fallback and security header rules of ADR-0082 and ADR-0099, the cookie's attributes, the version gate headers (ADR-0111), and the emails read in the mail catcher (recipient, language, subject, exact form of the link).
8. **Helpers every backend provides** for the operator part. The command `operators create` (`contract/commands.md`), which under the conformance settings gives the created operator the fixed TOTP secret of rule 2, so the suite computes the second-factor codes itself; `operators totp-code` exists for the same purpose and only under the conformance settings or in development. And the read route `GET /api/operator/audit-events`: it arrives with the operator operation frame and is **never a gap**, because the suite needs it; only the audit explorer screen is a later module. With them the suite needs no database access to assert that an operation was audited. On a backend that has no operator module yet, the cases that need these helpers are declared gaps until its operator slice; from that slice on, the helpers are never a gap. *(Read through BKO-D43 of the [BKO spec](../specs/BKO-backoffice.md): production refuses the fixed secret, so `contract/conformance.env` never holds it, a `development` process of the stack does; `operators create` writes no factor.)*
9. **Isolation by fresh data.** A black-box suite cannot clone a database per test (ADR-0031). Each test signs up its own account with a unique address, which brings its own personal organization (ADR-0044), and uses nothing created by another test; nothing is cleared globally; tests run in parallel. Tests that touch global state (rate-limit counters per address, runtime settings, a stopped container) run in a serial group, each with its own client address.
10. **Process-level cases are in the suite** (`process/`), through the stack helper shared with `e2e/`: on stop, `/readyz` fails before connections are refused and an open request completes (ADR-0080); the backend refuses to start on a database that is behind or belongs to another project. The production cookie in three browsers stays a Playwright test in `e2e/`.
11. **The reference passes first.** A case enters the suite only when the FastAPI backend passes it, in the same CI. When a case fails on the reference, either the backend has a bug or the suite states something the contract does not: the fix says which, and `contract/behavior-cases.md` is corrected in the same change. It is never another backend's defect.
12. **Written once.** A behavior observable from outside is tested in the suite, not a second time in a backend's tests. The reference backend's own pytest tests stay in `backend/tests/`, for speed and for kind B. One accepted duplicate: the reference keeps its own pytest shutdown test beside `process/`.
13. **Declared gaps.** For a non-reference backend, the run reads `backend-<name>/conformance-gaps.toml`, skips the declared cases, and fails on an undeclared difference or an expired date (ADR-0125).
14. **`auth/` runs alone too:** against the consumer application of an authentication module (ADR-0073), given only its base address. This is how a module is proven before it leaves the repository.
15. **Every mobile or operator addition has a case:** a `CONF-` case, or a `CASE-` case where HTTP cannot see it (span attributes, a token absent from logs, a start-up refusal caused by a setting).
16. **In CI** (ADR-0123, rule 8): one job per backend, `conformance (<backend>)`, on every pull request that touches that backend, `contract/` or `conformance/`; a change in `contract/` or `conformance/` runs every backend's job.

## Kind B: the named cases

- The list is part of `contract/behavior-cases.md`. It is filled from the proofs each step of the work must give (from the empty shell to production readiness) and from each record's "Proof" and "Tests" paragraphs (ADR-0009, ADR-0018, ADR-0019, ADR-0046, ADR-0053, ADR-0068, ADR-0081, ADR-0085 and the others). It is a restatement, not a new decision.
- Each backend has one test per case, carrying the identifier in the form its framework uses: `@pytest.mark.req("CASE-…")` in the reference (ADR-0030), the identifier at the start of the test name in TypeScript and in Rust.
- A CI check reads each backend's test report (JUnit XML) and fails when an identifier of the list has no passing test and no dated gap.
- The list states *what* must hold. *How* each backend controls the clock or injects the fault is its own business.
- Typical cases: a task is enqueued in the business transaction (rollback leaves none, commit leaves one); no transaction is open during an external call; a failing commit gives an error; no secret reaches a log or a span; hashing stays under its memory budget; comparable work for an unknown account; the database rights of ADR-0081 equal the declared ones; the stored-format vectors (ADR-0122).

## Kind C: fuzzing

Schemathesis, run from its container image against each backend with the committed document, on the operations that need no elaborate set-up, with two assertions: no `5xx`, and every response valid for the document. It is a separate, **non-blocking** job, nightly and on changes to `contract/`: it is slow and its failures are sometimes noise. It is a net under kinds A and B, not a substitute. If it cannot be driven from the container against a server that requires a session cookie, kind C is dropped, not written by hand. It gets its own record if it ever becomes blocking.

## What this asks of the FastAPI project

1. The tests of the reference that prove a contract or security guarantee are split: what can be stated from outside is written in `conformance/`, and not in pytest; the rest stays in pytest and carries its `CASE-` identifier.
2. `contract/behavior-cases.md` and `contract/conformance.env` are written with the first cases.
3. The end-to-end stack takes the backend image as a parameter.

The order is in the spec CTR: the project and its first cases with the first complete path (sign-up and sign-in), the security suite when accounts are completed (password reset, email change, rate limiting, the suite of ADR-0046), each later route with its cases.

**Cost, stated.** The suite is the largest new piece of work several backends bring, larger than either port's own tests, and it is paid by the FastAPI project, before the second backend starts. Its side benefit is real with one backend: the security guarantees are tested on the production image, through the proxy, which in-process tests never do.

**Depends on:** ADR-0017, ADR-0020, ADR-0030, ADR-0031, ADR-0034, ADR-0044, ADR-0046, ADR-0054, ADR-0057, ADR-0073, ADR-0080, ADR-0082, ADR-0083, ADR-0089, ADR-0099, ADR-0107, ADR-0111, ADR-0120, ADR-0122, ADR-0123, ADR-0125, ADR-0135, ADR-0190.

## Sources

Checked on 2026-12-14.

- [Vitest](https://vitest.dev/) (5.1.2)
- [Playwright, API testing](https://playwright.dev/docs/api-testing) (1.66.0, 2026-12-10)
- [Hurl](https://hurl.dev/) (8.1.0, 2026-10-27) and [its samples](https://hurl.dev/docs/samples.html)
- [Schemathesis](https://schemathesis.readthedocs.io/) (4.35.3, 2026-12-09) and [stateful testing](https://schemathesis.readthedocs.io/en/stable/guides/stateful-testing/)
- [Mailpit, API](https://mailpit.axllent.org/docs/api-v1/)
- [RealWorld, backend specification: one OpenAPI file and one shared test suite for many backends](https://docs.realworld.show/specifications/backend/introduction/)
- [OpenID Foundation conformance suite: one suite run against many implementations](https://gitlab.com/openid/conformance-suite/)
- [Dredd (archived 2024-11-08)](https://github.com/apiaryio/dredd)
- [cargo-nextest, JUnit output](https://nexte.st/docs/machine-readable/junit/)
- Not verified: whether Schemathesis can be run entirely from its container against a cookie-authenticated server; the release day of Hurl 8.1.0, given as 27 or 28 October 2026 depending on the page.
