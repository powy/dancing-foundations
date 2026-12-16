# feat(backend): sign out everywhere, ending every session of the account

- **Task ID:** 2026-12-16-0006Z_none_sign-out-everywhere
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 44 of 66 on build/services-and-roles, base feat/email-change
- **Feature flag:** none

## Context
A signed-in account can end every one of its sessions at once with POST /api/auth/sign-out-everywhere (C02, ADR-0018). The route deletes every session of the account of the request's session, that one included and no other account's, clears the session cookie and answers 204. It writes the log line auth.sign_out_everywhere, with no details, in the same transaction. A request with no usable session gets 401 unauthenticated. The package gains end_all_sessions and sign_out_everywhere; the behavior cases (CONF-AUTH-011, CASE-AUTH-015), the audit code in stored-formats.md, the conformance cases, the contract document, the generated client and the three AGENTS.md files follow.

## Decisions made during the work
- To confirm: the route asks for no recent re-authentication. It only takes access away, and a person who lost a device must be able to use it at once. The alternative was require_recent_authentication, as for the sensitive changes of ADR-0070.
- To confirm: a request with no usable session answers 401, where sign-out answers 204. The account is found from the session, so with none there is nothing to act on.
- To confirm: the log line is written only when at least one session was deleted, as for sign-out; the number of sessions is not recorded, since the audit code allows no details.
- To confirm: no page or button is built here; the Profile page's button belongs to the account pages item.
- Recorded in the agent-log as two decisions.

## Open points
- The Profile page's "sign out everywhere" button does not exist yet; until the account pages are built the route is reachable only through the API.
- No rate limit; rate limiting is a later item.

## How to check
- mise run lint, mise run typecheck, mise run test:unit.
- mise run services:test, then mise run test: backend/tests/database/test_sign_out_everywhere.py shows three sessions of an account ended and another account's kept, the cookie cleared, the used token refused afterwards, and a request with no usable session refused with nothing deleted.
- mise run conformance (needs Docker).

## Verification
- lint, typecheck and test:unit pass; mise run test passes with 582 backend tests (3 new, for CASE-AUTH-015), 116 package tests and the CASE- coverage check.
- mise run conformance: 71 tests pass, among them the three new cases of conformance/auth/sign-out-everywhere.test.ts.
- mise run e2e was not run: no page changed.
- Red-test gate: the tests were written with the code, not before; the arbiter was not consulted.
- Review: not run as a separate loop; the author's own pass only.
