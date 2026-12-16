# feat(backend): sign in with a password and sign out

- **Task ID:** 2026-12-15-2215Z_none_sign-in-and-out
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 38 of 66 on build/services-and-roles, base feat/sign-up
- **Feature flag:** none

## Context
Sign in and sign out of C02 are built on the session contract of ADR-0018 and the hashing of ADR-0019. POST /api/auth/sign-in answers one 401 unauthenticated for a wrong password, an address with no account, an address that is not one and an account that is not active, and in all four the submitted password is verified against a hash, the stored one or the dummy hash made at start. The password is checked between two units of work with no transaction open. A right password stores a session, writes the log line auth.sign_in_succeeded, replaces an outdated hash in the same sign-in, ends the session the request carried and sets the cookie; every refusal writes auth.sign_in_failed with the method only. POST /api/auth/sign-out deletes the session of the cookie on the server, writes auth.sign_out when one was ended, clears the cookie and answers 204 with or without a session. The authentication package gains the services (sign_in.py) and the statements of the sessions table (session_store.py, which takes start_session out of sign_up.py); the application adds the two routes. The contract gains the cases CONF-AUTH-004 to 006 and CASE-AUTH-006 to 008, and the conformance suite the sign-in and sign-out tests.

## Decisions made during the work
- To confirm: the sign-in routes are not behind a release flag. Signing in needs an account and only the sign-up routes, behind sign_up, create one; the alternative was reusing the sign_up flag.
- To confirm: a refusal is 401 with the existing code unauthenticated, no new problem code, with Cache-Control no-store.
- To confirm: a non-address or an unknown address is answered 401 like a wrong password, not 422; only a body that is malformed or a password over 1024 characters is 422, before any hash, which tells nothing about accounts.
- To confirm: an account that is not active (blocked, being_deleted) is refused alike and costs one dummy hash, never the stored one.
- To confirm: sign-out deletes the session row (ADR-0018: deletion at logout, and the table grants DELETE) instead of setting revoked_at, and answers 204 even with no session, a bad token or an ended one, clearing the cookie; the alternative was 401 without a session.
- To confirm: a sign-in ends the session its request carried, whoever it belonged to, as "rotation at login" asks; other sessions of the account stay.
- To confirm: the stored hash is replaced by a conditional update (only while it is still the verified one), so two sign-ins at once cannot write an older hash over a newer one.
- To confirm: a failed sign-in log line has the account as actor when it exists and no actor otherwise (stored-formats.md), and never an address.
- To confirm: the sign-in answer is 200 with account_id and the normalized email, like the sign-up completion.
- To confirm: the cookie test of ADR-0082 in e2e stays fixme: it needs an account, which needs a link read in Mailpit, and the e2e stack has no mail server; the sign-up pages item removes it.
- To confirm: no rate limit and no reading of a session on a request (current account) are built, as the goals say.

## Open points
- Unknown and known addresses cost about the same hashing work, but the known path also reads the credential and a re-hash when parameters are outdated; ADR-0122 promises no equal timings.
- The session reader (expiry, last_seen_at update) arrives with the first route that needs a signed-in account.
- A successful sign-in with real accounts is proved by backend tests only; the conformance suite has no account it can sign in with.

## How to check
- `mise run lint`, `mise run typecheck`, `mise run test:unit`, `mise run test` (needs `mise run services:test`).
- `mise run conformance` runs CONF-AUTH-004 to 006 against the production image (needs Docker).

## Verification
- lint and typecheck pass; mise run test passes with the case coverage check (backend tests in tests/database/test_sign_in.py: 7 new, 111 package tests); conformance: 55 tests pass against the production image.
- Red-test gate: the tests were written with the code, not before; the arbiter was not consulted.
- Review: not run as a separate loop; the author's own pass only.
