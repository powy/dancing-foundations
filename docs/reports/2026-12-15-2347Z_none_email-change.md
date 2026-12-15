# feat(backend): change the email address of an account, confirmed from the new address

- **Task ID:** 2026-12-15-2347Z_none_email-change
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 43 of 66 on build/services-and-roles, base feat/reauthentication
- **Feature flag:** none

## Context
A signed-in account whose last proof of identity is recent (ADR-0070, point 1) asks for a new address with POST /api/auth/email-change. A single-use link goes to the new address and a notice to the current one. The address of the account changes only when the link is used, with POST /api/auth/email-change/complete, which sets the new address as verified, tells the former one and leaves the account's sessions as they are. The route is the first user of the dependency require_recent_authentication. A request for the account's own address or for one another account has gets the same 202 and writes and sends nothing, so the answer tells nobody whether an address has an account; a link whose address was taken in the meantime answers 409. The behavior cases (CONF-AUTH-010, CASE-AUTH-013, CASE-AUTH-014), the two audit codes, the three emails with their French drafts, the setting APP_EMAIL_CHANGE_LINK_LIFETIME_SECONDS, the conformance cases and the generated client are updated with it.

## Decisions made during the work
- To confirm: the notice to the current address is sent at the request, and a second one to the former address when the change is confirmed. The default content asks for a notice to the old address and lists "email changed" among the security emails that are always sent; both are cheap and neither is a setting. The alternative was a single notice.
- To confirm: a request for the account's own address, or for an address another account has, answers 202 like any other and writes nothing, in the manner of sign-up. The alternative was to answer 409, which tells a signed-in person whether an address has an account.
- To confirm: the link has its own setting, APP_EMAIL_CHANGE_LINK_LIFETIME_SECONDS, 30 minutes like a reset link; C02 gives no value for it. The alternative was reusing the reset setting.
- To confirm: the completion needs only the link, not a session, as a reset does: the proof of identity is asked at the request, and the link only reaches the address the person can read. The alternative was to require a session of the same account at completion too.
- To confirm: a new request consumes the account's earlier unused email-change links, so the last one is the only one that works.
- To confirm: confirming does not end the account's sessions, since the password does not change; the address becomes verified at the instant of confirmation.
- To confirm: the link in the email points to /confirm-email#token=…, in the fragment like the other links (ADR-0050); the page that opens it is part of the account pages item, not built here.
- To confirm: no problem code was added: a dead link is invalid_link, an address taken since is conflict (as sign-up's completion), a stale proof is reauthentication_required, which is no longer awaiting its first route in test_problem_registry.py.
- Recorded in the agent-log as assumptions and decisions of the work above.

## Open points
- The email link opens /confirm-email, which has no page yet: until the account pages are built, a person can confirm only by sending the token to the API.
- No audit_events record is written (the table is not built); the change is recorded in auth_events, with auth.email_change_requested and auth.email_changed, neither with the addresses.
- No rate limit on requests: each one sends two emails; rate limiting is a later item.

## How to check
- mise run lint, mise run typecheck, mise run test:unit.
- mise run services:test, then mise run test: backend/tests/database/test_email_change.py shows the address unchanged after a request, changed after the link is used, the former address told, a stale proof refused with 403, and an address taken in the meantime refused with 409.
- mise run conformance and mise run e2e (both need Docker).

## Verification
- lint, typecheck and test:unit pass; mise run test passes with 579 backend tests, 116 package tests and the CASE- coverage check; 11 of the backend tests are new, for CASE-AUTH-013 and CASE-AUTH-014.
- mise run conformance: 68 tests in 11 files pass, among them the five new cases of conformance/auth/email-change.test.ts.
- mise run e2e: 16 passed.
- Red-test gate: the tests were written with the code, not before; the arbiter was not consulted.
- Review: not run as a separate loop; the author's own pass only.
