# feat(backoffice): let an operator sign in with a second factor and sign out

- **Task ID:** 2026-12-24-2343Z_none_operator-sign-in
- **Spec / slice:** docs/specs/BKO-backoffice.md, slice BKO-S1 (part: an active operator signs in with a password and a second factor, and signs out)
- **Ticket:** none
- **PR:** none yet · Stack: 5 of 82 on feat/operator-second-factor-functions, base feat/operator-invitation-acceptance
- **Feature flag:** none

## Context
An enrolled operator had no way to sign in. Four routes under `/api/operator/auth` now do it (BKO-R2, BKO-R3, BKO-R6, ADR-0116). The first takes the address and the password. The second takes a code of the authenticator or a recovery code, uses it up and opens the session. The third shows the session and the last ends it.

A wrong password, an unknown address, an account's address and an operator who is invited or suspended all get the same answer, for the work of one password check. Between the two steps the browser holds a pending sign-in for 5 minutes, which opens the second step and nothing else.

A session ends after 30 minutes without a request, 12 hours after the sign-in, or at the sign-out. The operators' cookies have names of their own, so an account's session opens nothing in the operators' API and an operator's opens nothing in the public one. A bearer token is never read. Suspending an operator ends their sessions from the next request. Each sign-in writes an audit event with the kind of code used.

Two migrations add a table for the pending sign-ins and give the application's role the rights the sign-in uses. Attempts are not limited yet and no command starts the backoffice's process, so this API is not to be opened to anyone.

## Decisions made during the work
All are recorded in BKO-D45 of the spec, but the last, which the description of `start_sign_in` holds.
- To confirm: the pending sign-in is a row of a sixth table, `operator_pending_sign_ins`, where ADR-0116 rule 1 lists five. The server can end it, and no reader of `operator_sessions` can take it for a session. Alternatives: a session marked incomplete, which every later route would have to refuse; an encrypted cookie with no row, which the server cannot end.
- To confirm: the answers are `401 unauthenticated` for wrong credentials, `401 operator_session_required` without a pending sign-in or a session, and `403 incorrect_second_factor` for a wrong code, after which the right one can follow.
- To confirm: the second step names the kind of code, `totp` or `recovery_code`. Alternative: guess it from the shape of the code.
- To confirm: a sign-in ends the session the same browser had, and no other session of the operator.
- To confirm: two settings can shorten the session's 30 minutes and 12 hours and cannot lengthen them. A shorter idle delay applies to the open sessions too, a shorter total to the next sign-ins only.
- To confirm: the audit code is `access.operator_signed_in`. A sign-out writes no event, since ADR-0116 rule 14 does not ask for one.
- To confirm: the email that tells an operator of a new sign-in (ADR-0116 rule 14) is not built, and no part of the plan names it yet. Add it to the plan before anyone uses the backoffice.
- To confirm: of two sign-ins made at the same moment, right after the password hash parameters were raised, the second is refused and has to be sent again. Alternative: check the password a second time, which breaks the rule that every refusal costs the same work.

## Findings
- The second step declared one `403` and has two: the check of a request's origin answers there as well. The conformance suite refused the undeclared one, and the document now lists both.
- An address with a NUL character passes the check of an address's form, and PostgreSQL then refuses it. The sign-in answered `500` until the review found it. The public sign-in, `platform/accounts/sign_in_routes.py`, takes the same path and is unchanged here.

## Open points
- The attempt limits and the audit of refused attempts (BKO-R8) come next. The cases `CONF-OPS-006` to `CONF-OPS-008` share one operator and give more than five wrong codes, so they will need operators of their own.
- The public sign-in needs the same correction for a NUL in the address, with its test.
- The password of an invitation's acceptance has no maximum length in its request, unlike the sign-in's.
- Whatever changes an operator's password or resets their access must delete their sessions and their pending sign-ins. `backend/AGENTS.md` says so.

## How to check
- `mise run services:test`, then `cd backend && uv run --locked pytest tests/database/test_operator_sign_in.py tests/database/test_operators.py tests/test_backoffice.py -m "database or not database"`: the rows written, the expiries, the equal work of the refusals, two requests at once, the rights.
- `mise run conformance`: `CONF-OPS-006` to `CONF-OPS-012` on the production image.
- Read first: `platform/operators/sign_in.py` (the locks, and what is read again after them), then `sessions.py`.

## Verification
- Red tests first: 28 failed on the routes that did not exist. The arbiter asked for three changes before the code: a test that every refusal costs one password check, a test that a shortened lifetime applies, and the choices written in BKO-D45. All were made. It approved the changes to existing tests: the rights, the head revision, the purges and the audit codes.
- Review: the behavior, quality and security reviews found nothing blocking. General review: done, findings in .agent-review/round-1/general-review.md (three P2, one P3). Of 12 findings the arbiter accepted 10, one as blocking (the NUL in the address), and rejected two of the P2: reading the clock again after the lock, against the project's rule for the clock, and applying a shorter total to open sessions, against the stored format. The 10 are corrected, one of them by documenting the behavior. A second round on the corrections found nothing, and the arbiter approved the tests they changed.
- The project's check, run on the commit before the one that adds this line: "every job of the fast check passed; left to GitHub's CI: dependencies,services,image,image-scan,e2e (the smoke test ran)". It ran lint, types, the unit, frontend (175) and backend tests (1493), those of the authentication package (267), the schema, the base's tests on the new schema (1419), conformance (222 cases) and the end-to-end smoke test (5). The whole end-to-end suite did not run.
- Size: about 950 lines of code added outside tests, contract and documents, and about 400 generated. It is above 400 because the password, the second factor and the session only work together: with one missing, nobody signs in.
