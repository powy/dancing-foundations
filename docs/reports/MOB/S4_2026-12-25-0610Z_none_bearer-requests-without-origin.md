# feat(auth): accept requests with neither origin nor cookie

- **Task ID:** 2026-12-25-0610Z_none_bearer-requests-without-origin
- **Spec / slice:** docs/specs/MOB-mobile-app.md, slice MOB-S4 (part: a request with neither Origin nor cookie passes on the signed-out routes)
- **Ticket:** none
- **PR:** none yet · Stack: 5 of 36 on docs/mobile-spec-documents, base feat/bearer-lifetimes
- **Feature flag:** none

## Context
The mobile application is not a browser: it sends no `Origin`, so the CSRF check refused its sign-in, its sign-up request and every change it made with a token. A request that carries neither an `Origin` nor a cookie now passes with the custom header `X-CSRF-Protection: 1` alone (MOB-R11, ADR-0107, still proposed).

Nothing changes for a browser. An `Origin` that is present must still be the application's own, and a request with a cookie must still have one. The custom header stays mandatory, and no CORS header is ever sent, so a page of another site cannot add it.

## Decisions made during the work
- To confirm: the rule covers every route under `/api`, those called with a bearer token included, not only the routes used signed out.
  ADR-0107 (contract point 6) named only the latter, but the application sends no `Origin` with its token either, and ADR-0018 exempts bearer requests. The record, the specification's contract table and MOB-R11 now say so. Alternative: a list of routes in the check. Recorded in the agent-log.
- To confirm: "no cookie" means no `Cookie` header at all, whatever it holds.
  It is the strictest reading. A client that keeps a cookie set by a proxy is therefore refused with `403`, so the specification now says that the mobile application sends none. Alternative: look for the session cookie only. Recorded in the agent-log.
- To confirm: the rule applies whether bearer sessions are on or off.
  The record names no setting, and the custom header still stops a page. Alternative: only while `APP_BEARER_SESSIONS_ENABLED` is on. Recorded in the agent-log.
- `check_csrf` takes the presence of a cookie as a keyword whose default is the strict answer. The base branch's backend, which CI runs with this package, does not pass it and keeps the old refusal. Recorded in the agent-log.

This replaces one decision of the bearer transport's report: a request with a bearer token no longer needs an `Origin`.

## Open points
- That the mobile application's HTTP client can be told to send no cookie is to be checked on a real build, in MOB-S5.
- `test_no_transaction_is_open_while_a_job_waits_on_an_external_call` fails now and then under load. It reads the state of the database sessions once, so it may see a short transaction of the worker's own; that cause is not proved. Reading it several times would tell the two apart.
- ADR-0018 keeps its text until ADR-0107 is accepted, as the specification says.

## How to check
- `mise run conformance`: `CONF-MOBILE-013` in `conformance/auth/requests-without-origin.test.ts`, and `CONF-SESSION-001` for the refusal with a cookie.
- `uv run --locked --directory packages/auth pytest tests/test_csrf.py` and `uv run --locked --directory backend pytest tests/test_session_guard.py`.
- To read first: `check_csrf` in `packages/auth/src/foundation_auth/csrf.py`.

## Verification
Tests first: the four new acceptances of the conformance suite, two in the backend and nine in the package failed for the expected reasons before the code. At the red-test gate the arbiter asked for one change, a real check that no answer opens the API to another origin; it was made, with two smaller ones.

Review: correctness, design and risk reviewers, a general review by another model, then the arbiter. No blocking finding. Seven minor findings were corrected, among them a missing case: a valid bearer token without the custom header. Two were rejected: an empty `Cookie` header in the conformance suite, already covered in the backend, and a required keyword, which would break the base branch's backend.
General review: done

The project's check first failed on one database test out of 1,399, `test_no_transaction_is_open_while_a_job_waits_on_an_external_call`; every other job passed, conformance (236) and the end-to-end smoke test included. The test runs the queue's worker and sends no HTTP request. It had passed in an earlier run of the whole suite on the same production code, and passed 12 times out of 12 alone. The second run of the check passed whole, with only this sentence and the next written after it: unit tests (765 in `scripts/`, 699 in the backend, 209 in the authentication package), frontend (175), database tests (1,399), conformance (236) and the smoke test. Its last line: "every job of the fast check passed; left to GitHub's CI: dependencies,services,compatibility,image,image-scan,e2e (the smoke test ran)". The base branch's tests were not run with this package here.

Size: about 215 added lines without this report, of which about 175 are tests.
