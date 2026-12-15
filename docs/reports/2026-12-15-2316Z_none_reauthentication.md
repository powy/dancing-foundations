# feat(backend): require a recent re-authentication before a sensitive change

- **Task ID:** 2026-12-15-2316Z_none_reauthentication
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 42 of 66 on build/services-and-roles, base feat/password-reset
- **Feature flag:** none

## Context
A sensitive change (the email, the sign-in methods, a data export, the deletion of the account) needs a proof of identity less than ten minutes old (ADR-0070, point 1). A session records its last proof in sessions.reauthenticated_at: a sign-in sets it, and so does POST /api/auth/reauthenticate, which takes the password again and answers 204. The new dependency require_recent_authentication, exported by platform/accounts/api.py, answers 401 unauthenticated when a request has no usable session and 403 reauthentication_required when the proof is too old; the page then asks for the password and retries. Reading the session of a request is built with it: the token's hash, the absolute and idle expiries, an account that must be active, and last_seen_at updated when due. The age is the new setting APP_REAUTHENTICATION_MAX_AGE_SECONDS (600). The behavior cases (CONF-AUTH-009, CASE-AUTH-012, CASE-SESSION-007 and 008), the two problem codes, the two auth_events actions, the conformance cases, the settings and the generated client are updated with it.

## Decisions made during the work
- To confirm: a wrong password answers 403 with the new code incorrect_password, not 401, so a page can tell a wrong password from a lost session. The alternatives were reusing unauthenticated, or a 422 field error on the password.
- To confirm: a stale proof answers 403 with the new code reauthentication_required, checked in a dependency that raises (rule 21); a missing or expired session answers 401 unauthenticated.
- To confirm: the maximum age is 10 minutes, ADR-0070's example, as the setting APP_REAUTHENTICATION_MAX_AGE_SECONDS; a proof exactly that old is not recent.
- To confirm: only the password method is built. An account with no password gets incorrect_password and the same hashing work as a wrong password; the provider and email-code methods of ADR-0070 wait for the work that adds those accounts.
- To confirm: no sensitive route exists yet, so no product route uses the dependency. The test mounts one on its own copy of the application; the email change, the next item, is the first real user. For the same reason reauthentication_required is listed as awaiting its first route in test_problem_registry.py.
- To confirm: no frontend page. The password prompt belongs with the first page that needs it.
- To confirm: the two new auth_events actions, auth.reauthenticated and auth.reauthentication_failed, carry the method local, like sign-in; a request with no session writes nothing.
- To confirm: the pure decision is_recent and its default live in sessions.py, not in the module that reads the database, because the package's own tests run without the asyncio driver.
- Recorded in the agent-log as one decision (the codes) and one assumption (scope).

## Open points
- A successful re-authentication does not replace an outdated password hash, as sign-in does.
- Reading a session makes one write per five minutes of use (last_seen_at); no route outside the dependency reads a session yet.
- tests/rules.test.ts of the frontend fails on this VM without this change, as the previous report says; the real dependency check in mise run lint passes.

## How to check
- mise run lint, mise run typecheck, mise run test:unit.
- mise run services:test, then mise run test: backend/tests/database/test_reauthentication.py shows a sensitive change refused with 403 reauthentication_required, then accepted after POST /api/auth/reauthenticate; the CASE- coverage check passes.
- mise run conformance (needs Docker): the three CONF-AUTH-009 cases.

## Verification
- lint, typecheck and mise run test pass (backend and package suites, CASE- coverage included); test:unit passes with 116 package tests; 9 new database tests and 3 new package tests cover the new cases.
- mise run conformance: 63 tests in 10 files pass, among them the three new cases of conformance/auth/reauthentication.test.ts. The end-to-end suite was not run.
- Red-test gate: the tests were written with the code, not before; the arbiter was not consulted.
- Review: not run as a separate loop; the author's own pass only.
