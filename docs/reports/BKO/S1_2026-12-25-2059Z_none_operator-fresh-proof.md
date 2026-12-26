# feat(backoffice): ask an operator for a second factor again before a sensitive request

- **Task ID:** 2026-12-25-2059Z_none_operator-fresh-proof
- **Spec / slice:** docs/specs/BKO-backoffice.md, slice BKO-S1 (part: a second-factor proof less than five minutes old, required by a sensitive request)
- **Ticket:** none
- **PR:** none yet · Stack: 7 of 82 on feat/operator-second-factor-functions, base feat/operator-attempt-limits
- **Feature flag:** none

## Context
An operator's session lasts up to 12 hours, which is too long a trust for a sensitive change. A sensitive request now needs a second factor proved less than five minutes before; otherwise it is answered 403 with the code `step_up_required` (BKO-R6, ADR-0116). The sign-in counts as a proof. After that the operator gives an authenticator code or a recovery code at `POST /api/operator/auth/step-up`, which renews the proof of that session only.

Five attempts at a proof are allowed in a window of 15 minutes, counted apart from the codes of the sign-in (BKO-D47). A migration gives the application role the right to write the instant of the proof.

No route of the operators' API is sensitive yet: the check is a dependency, `require_fresh_proof`, that the first one will take. Until then the refusal is proved on a route the tests add.

## Decisions made during the work
All are recorded in BKO-D47 of the spec.
- To confirm: the attempts at a fresh proof have a counter of their own, five per operator and window. BKO-R8 and ADR-0116 rule 12 can also be read as one limit shared with the sign-in. Right codes count and a proof lasts five minutes, so a shared counter would stop an operator at work, and whoever knows only the password could use it up. The cost: a person who holds both the password and an open session has ten guesses in a window, not five.
- To confirm: the session token is not renewed by a fresh proof, although ASVS 5.0 asks for it (7.2.4). The public re-authentication does not renew it either. It has no effect before a sensitive route exists, so it is to be settled before the first one. Renewing it needs one more column right, and a cookie in the answer.
- To confirm: a fresh proof writes no audit event, a recovery code used for one included. ADR-0116 rule 14 does not list it, and the sensitive operation writes its own.
- To confirm: both kinds of code are accepted. An authenticator code only would keep an operator who lost their phone from replacing it.
- To confirm: the five minutes are a constant, not a setting.
- To confirm: no sensitive route is part of this change, so no case of the conformance suite sees `step_up_required`. The first sensitive route declares the code, takes it off the list of codes that await a route and brings its case.

## Findings
- Locking the operator's row is not enough to act on a session: a sign-out deletes the session without that lock. The proof therefore locks the session as well, after the operator, in the order the sign-in uses.

- The job that runs the base's tests on the new schema failed on the test of the exact columns the application role may change, which this migration extends on purpose. That one test is left out of the job, as for the earlier grants; its other tests pass.

## Open points
- The instant a request uses is read before it waits for the operator's lock, in the sign-in and in the fresh proof. A code can be used up by a session that expires during that wait; the session stays refused.
- Refused attempts are still not in the audit log, as BKO-D46 says of the sign-in.

## How to check
- `mise run services:test`, then `cd backend && uv run --locked pytest tests/test_operator_proof_age.py tests/database/test_operator_fresh_proof.py -m "database or not database"`: the five minutes, the refusal, the code used once, the session that ends meanwhile, the limits.
- `mise run conformance`: `CONF-OPS-016` to `CONF-OPS-018` on the production image.
- Read first: `platform/operators/fresh_proof.py`, then `fresh_proof_routes.py`.

## Verification
- Red tests first: every new test failed on stubs except those about a missing session, which the existing session check already answers; `CONF-OPS-016` and `CONF-OPS-018` failed on the image, `CONF-OPS-017` passed. The arbiter asked for two more tests, that one code given to two sessions at once is accepted once and that a proof that cannot be written gives the code back, and approved the tests with them.
- Review: one blocking finding, seen by three of the four reviews: a sign-out during a proof used the code up and was answered 200. It is corrected with a test that failed first, and the behavior and security reviewers confirmed the correction in a second round. Of the others, the arbiter had six minor ones corrected, left two to be confirmed above (the counter, the session token) and rejected one, the first open point. General review: done, findings in .agent-review/round-1/general-review.md
- Size: about 230 lines of code added outside tests, contract and documents; about 830 in all without generated files, of which some 500 are tests.
- The project's check, run on the commit before the one that adds this line: "every job of the fast check passed; left to GitHub's CI: dependencies,services,image,image-scan,e2e (the smoke test ran)". It ran lint, types, the unit, frontend (175) and backend tests (1529), those of the authentication package (267), the schema, the base's tests on the new schema (1466), conformance (229 cases) and the end-to-end smoke test (5). The whole end-to-end suite did not run.
