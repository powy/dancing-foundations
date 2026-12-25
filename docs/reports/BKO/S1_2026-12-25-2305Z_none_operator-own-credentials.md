# feat(backoffice): let an operator change their own password, factors and recovery codes

- **Task ID:** 2026-12-25-2305Z_none_operator-own-credentials
- **Spec / slice:** docs/specs/BKO-backoffice.md, slice BKO-S1 (part: an operator changes their own password, factors and recovery codes)
- **Ticket:** none
- **PR:** none yet · Stack: 8 of 82 on feat/operator-second-factor-functions, base feat/operator-fresh-proof
- **Feature flag:** none

## Context
An operator could sign in and prove their second factor again, but could not change anything about their own access. Through the operators' API they can now change their password, add and remove authenticators, replace their recovery codes, and list and end their other sessions (BKO-R52). Every change needs a second factor proved less than five minutes before, checked again under a lock in the transaction that writes, and leaves an audit event.

The last authenticator cannot be removed: the request is answered 409. Two removals sent at once cannot get round it, since each waits for the operator's row.

A fresh proof now also gives the session a new token, so that a token copied before the proof does not gain its rights. A migration gives the application role the right to write that column.

The backoffice still has no page: this is the API only.

## Decisions made during the work
The reasons and alternatives are in BKO-D48 and BKO-D49 of the spec.
- To confirm: a fresh proof renews the session's token (BKO-D48), as ASVS 5.0 asks (7.2.4). The cost: a request sent with the former token meanwhile is answered 401, and an answer lost on the way signs the browser out. The public re-authentication still keeps its token.
- To confirm: a sign-out sent with the former token once the proof is written ends nothing. That session lives until it expires or until the operator ends their other sessions. Ending it would need a column that remembers the former token.
- To confirm: changing the password also takes the current password, which the requirement does not ask for. The sign-in counts as a fresh proof, so an open browser would otherwise be enough to take the access over. The attempts are counted with those of the sign-in, so someone who uses them up from outside also delays a change.
- To confirm: a new password ends the operator's other sessions and unfinished sign-ins, and keeps the current session. The other changes end no session.
- To confirm: "the last factor" is the last confirmed authenticator. Recovery codes do not count, since they run out.
- To confirm: an operator may have several authenticators, with no limit on their number and no name, only a date. The addresses of the enrollment add one; an enrollment open in the browser is served first, even beside a session.
- To confirm: ending the other sessions needs a fresh proof, as BKO-R52 says, where the spec's table of endpoints asked for a session only.
- To confirm: `GET /api/operator/auth/factors` is added to the spec's endpoints, since a page needs the identifiers to remove one; the list of sessions is not paged.
- To confirm: five audit codes, one per change and without details. ADR-0116 names the factor changes only.
- To confirm: the refusal of a proof that is too old is tested in the backend, not in the conformance suite, which cannot move the clock.
- To confirm: the secret scan has one more exception, in `.betterleaksignore`, with an expiry date: it takes the name of an error code in the generated `contract/openapi-operator.json` for a password. The exception names a line, so it has to follow when that line moves.

## Findings
- Renewing the token broke a sign-out that arrives during the proof: it waited for the lock, then looked for a token that no longer existed. The session is now found first and deleted by its identifier.
- The conformance suite showed that the new routes did not declare the refusal of a request without its CSRF header; they do now.
- `CONF-OPS-001` stops at 90 seconds and takes about 75 on an idle machine: it fails when something heavy runs beside the suite.

## Open points
- No email tells an operator that their access changed, as none tells them of a new sign-in (ADR-0116, rule 14).
- The sign-in and the fresh proof still read the clock before they wait for the operator's lock; only the sensitive changes read it after.

## How to check
- `mise run services:test`, then `cd backend && uv run --locked pytest tests/test_operator_authenticator_removal.py tests/database/test_operator_own_access.py tests/database/test_operator_fresh_proof.py -m "database or not database"`: each change, its refusals, the last authenticator, the sessions and proofs that end during a request.
- `mise run conformance`: `CONF-OPS-016` and `CONF-OPS-019` to `CONF-OPS-023` on the production image.
- Read first: `platform/operators/own_access.py`, then `fresh_proof.py` and `fresh_proof_routes.py`.

## Verification
- Red tests first: 40 of the 43 tests of an operator's own access failed on stubs, and the new conformance cases failed on the image. The arbiter first asked for five changes to the tests, then approved them.
- Review: no blocking finding from the four reviews. The arbiter accepted the minor ones, one of them in part (it kept the verbs of the session routes), and all of those are corrected. Three were races: the sign-out above, a proof or session that expires during the wait for a lock, and lists read after the session had ended. Their 15 tests failed before the correction and pass since. General review: done, findings in .agent-review/round-1/general-review.md
- Size: about 1,000 lines added in the backend's code, as many in tests, above the usual 400. The five changes share the check of the proof, its lock and the renewed token, and the last-authenticator rule needs the addition and the removal together.
- The project's check, run on the commit before the one that adds this line: "every job of the fast check passed; left to GitHub's CI: dependencies,services,image,image-scan,e2e (the smoke test ran)". It ran lint, types, the unit, frontend (175) and backend tests (1593), those of the authentication package (267), the schema, the base's tests on the new schema (1488), conformance (234 cases) and the end-to-end smoke test (5). The whole end-to-end suite did not run.
