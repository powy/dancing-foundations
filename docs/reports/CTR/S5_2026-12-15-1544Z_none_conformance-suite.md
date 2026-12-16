# test(conformance): add the conformance suite, its stack parameter, its task and its CI job

- **Task ID:** 2026-12-15-1544Z_none_conformance-suite
- **Spec / slice:** docs/specs/CTR-backend-neutral-contract.md, slice CTR-S5
- **Ticket:** none
- **PR:** none yet · Stack: 30 of 66 on build/services-and-roles, base feat/contract-problem-codes
- **Feature flag:** none

## Context
`conformance/` is a new member of the pnpm workspace: a Vitest project that tests the API from outside. It calls the generated client and plain `fetch`, is given one address (`CONFORMANCE_BASE_URL`), imports no backend code and opens no database connection; a test of `scripts/` checks both. One wrapper checks every response the client receives against `contract/openapi.json`: the status is declared, the body is valid for its schema, and an error is `application/problem+json` with the members, the type and the parameters of its code in `contract/problem-codes.json` (CTR-R24, R26, ADR-0212). The wrapper has unit tests that feed it made-up faulty exchanges.

The suite runs on the end-to-end stack against the production image. `infra/e2e/conformance.yml` is added to the stack's Compose file: it starts the backend from `contract/conformance.env` and adds a `conformance` service, Node's official image in the proxy's network namespace, so the application is `https://localhost`. `IMAGE` is the stack's one parameter, and a wrong one fails before any case runs. `mise run conformance` builds the image and runs the pytest driver, which starts the stack, runs the suite and removes the stack, as `mise run e2e` does. A `conformance` job in `ci.yml` runs the task; it is planned for a change to `contract/`, `conformance/`, the stack, the image or the backend and frontend code (CTR-R25, R33).

The first cases are listed in `contract/behavior-cases.md` and each test title starts with its identifier: the error format and the table of invalid inputs (`CONF-ERR-001`, `002`, `009`, `010`, `011`), `GET /api/config` (`CONF-CONFIG-001`, `002`), the health checks (`CONF-PROC-001`, `002`) and the serving rules and security header values (`CONF-STATIC-001` to `006`). The standing rule of CTR-R31 is in `AGENTS.md` and `docs/implementation-checklist.md`.

## Decisions made during the work
- To confirm: ADR-0212 proposes Ajv as the validator of the wrapper (a new development dependency, ADR-0005 rule 14). The alternatives were the generated Zod schemas, which are made by the tool under test and have no error bodies, and a validator written for the suite. It is Proposed, so the owner can still choose another.
- To confirm: the stack runs the suite in `node:24.24.0-slim` with `NODE_TLS_REJECT_UNAUTHORIZED=0`, since the proxy's certificate comes from a private authority nothing trusts (the same reason Playwright's config sets `ignoreHTTPSErrors`). The alternative was to fetch Caddy's root certificate and give it to Node, which adds a step and a mounted file for no extra proof. The setting is only in the suite's container.
- To confirm: `contract/conformance.env` holds only `ENABLED_LOCALES=en,fr` for now. The lifetimes in seconds, the rate-limit windows, the release flags (none is declared), the bearer routes and the operator's fixed secret belong to settings no backend reads yet; each is added with the slice that creates it. The start-up refusal of a conformance-only setting in production (CTR-R25) has nothing to refuse yet and is left to the first such setting.
- To confirm: the conformance stack keeps the end-to-end stack's project name and subnet, so `mise run conformance` and `mise run e2e` never run at the same time (written on the task). A second address range would need a second set of `E2E_*` values for no use today.
- To confirm: the `conformance` job is planned for any backend or frontend change, because they change the image, not only for `contract/` and `conformance/` as CTR-R33 words it. The cost is one more job of up to 25 minutes on those pull requests; the alternative is to find a break only when a contract file changes.
- To confirm: `CONF-ERR-011` and `CONF-STATIC-006` are written for the 405 on a health check and a page address only, not for a method an `/api` route does not take, since the reference answers `404` there (see Findings). The alternative was to fix `core/frontend.py` here; that is a backend change outside this slice.
- To confirm: the rows of the invalid-input table for a body (`CONF-ERR-003` to `008`) are not written, since no route reads a body yet. The table and its set comparison are in place, and `contract/behavior-cases.md` says so.

## Findings
`POST /api/config`, a method the existing route does not take, is answered `404 not_found` by the production image, not `405 method_not_allowed` with `Allow`, which `CONF-ERR-011` states. The frontend's catch-all router is included last and answers every unknown method under `/api` with `404` before Starlette's partial match can report `405` (without the built frontend, the route answers `405`). ADR-0082 asks for "the API's proper error" there. The suite does not hide this: its case for `405` uses addresses the catch-all knows to reserve. Whether `405` under `/api` is the contract, and the fix in `core/frontend.py`, are for a backend change and are not made here.

## Open points
- `/readyz`'s `503` is declared in `contract/openapi.json` as `application/problem+json` with the `Readiness` body, but the backend sends `application/json`. The wrapper will refuse it the first time a case reaches a `503` through the client; no case does today, so the two are left to the change that adds one. `CONF-ERR-001` (every error is a problem document) also needs a carve-out for the probe.
- `CONF-ERR-003` to `008` and `012` are listed and untested on purpose (a body route, a route that fails); a test of `scripts/` names them, so a new listed case with no test fails it.
- Cases that call `/api` addresses with `plainFetch` (to read the raw answer) are not seen by the wrapper; the table of invalid inputs and the error cases check the problem format themselves.
- The cases that need a route with a body, a session or an email (CTR-S8 and later) are not here; `conformance/` has no `auth/`, `process/` or `organizations/` folders yet.
- `mise run conformance` takes the stack down at the end and removes its volumes; a run killed in the middle leaves it up, and the next run removes it first.

## How to check
From a fresh checkout of the branch, with Docker running:

1. `mise run lint` and `mise run typecheck` (the suite's lint and types are in them).
2. `mise run test:unit` (the plan of the CI jobs, the files of the suite and its stack).
3. `mise run conformance` builds the image, starts the stack with `contract/conformance.env`, runs 24 cases and the wrapper's own tests in Node's container, and removes the stack. The test `test_a_wrong_image_parameter_fails_clearly_before_any_case_runs` starts the stack on an image that does not exist and sees it fail, naming the image.

## Verification
- `mise run lint` and `mise run typecheck`: pass, with the suite's Biome and `tsc` and the new behavior-case lines.
- `scripts/` tests: 711 passed (the plan of the CI jobs updated for `conformance`; 7 new tests read the suite's files and the stack's override).
- `mise run conformance`, on the image built from this branch: 3 passed (the suite in the container, the settings read by the running backend, a wrong image refused). Inside the suite: 33 tests, 24 cases and 9 of the wrapper.
- Not run here: the `conformance` job on a GitHub runner. To verify on GitHub: the job passes on a pull request that changes `conformance/`, and a deliberate contract fault in a handler makes it fail.
- Review: two independent reviewers (correctness, design). Fixed: the client swallowed the wrapper's violation (now kept and failed after each test), declared error statuses skipped the code registry, the image build lacked the new manifest, entries of `errors` were not checked for extra members, the wrong-image test needed images a fresh runner lacks, two unproved claims in the case lines, listed cases without a test went unseen, the plan missed the driver's own files. Left as written: a Node image digest and a Renovate rule for it, hook entries in `lefthook.yml` for the new project, moving the stack code shared with the end-to-end tests into a helper module, and routing every `/api` call through the wrapper; they are small and the owner may want them as a follow-up.
- Red-test gate: the tests were written with the code, not before it, so the arbiter was not asked to approve red tests first.
