# feat(backoffice): refuse an operator's attempts after five in fifteen minutes

- **Task ID:** 2026-12-25-1955Z_none_operator-attempt-limits
- **Spec / slice:** docs/specs/BKO-backoffice.md, slice BKO-S1 (part: five wrong passwords or codes in fifteen minutes refuse an operator's further attempts)
- **Ticket:** none
- **PR:** none yet · Stack: 6 of 82 on feat/operator-second-factor-functions, base feat/operator-sign-in
- **Feature flag:** none

## Context
Nothing limited the guesses at an operator's password or second factor. Each step of the sign-in now counts the attempt before it checks anything, and answers 429 with the delay to wait after five in a window of 15 minutes (BKO-R8, ADR-0116, ADR-0085). Passwords are counted under the submitted address, and codes under the operator, authenticator and recovery codes together. A client address that tries many addresses has a limit of its own, 30.

The counters are those the public sign-in uses, under other keys: neither sign-in uses up the other's attempts. An address no operator has is limited alike. Sessions already open are not affected. When the limiter fails, or production has no secret for it, both steps answer 503 and check nothing.

Three settings hold the numbers. The window and the five attempts can only be made stricter. The audit of refused attempts and of lockouts is not built, so this API is still not to be opened to the internet.

## Decisions made during the work
All are recorded in BKO-D46 of the spec.
- To confirm: the refused attempts and the lockouts are not written to the audit log, though ADR-0116 rule 14 asks for it and BKO-D44 and BKO-D45 said it would come with the limits. It is a behavior of its own, and no part of the plan names it: add it before anyone uses the backoffice.
- To confirm: right attempts count as well as wrong ones, so a sixth sign-in in 15 minutes is refused even after five right ones. It is the rule of ADR-0085, and requests sent together cannot pass the limit. Alternative: count the wrong ones only, which needs a count taken back after each success.
- To confirm: the limit follows the address alone, from wherever the attempts come, as ADR-0116 rule 12 says. Whoever knows an operator's address can keep them from signing in, five requests per window, and an early refusal tells that somebody else tried the address. Alternative: the pair of client address and email the public sign-in uses, which gives five more passwords to each address an attacker holds.
- To confirm: passwords and codes have two counters of five, not one shared.
- To confirm: the window is 15 minutes at least and the attempts 3 to 5, by setting. Alternative: constants in the code.
- To confirm: the acceptance of an invitation and the enrollment are not limited: their secrets are too long to guess or were just shown to the person.
- To confirm: whether a fresh proof will share the counter of the sign-in's codes is left open. Sharing it could stop an operator at work, since right codes count and a proof lasts five minutes.

## Findings
- The window of the public sign-in is 60 seconds in the conformance suite and 15 minutes by default. `CONF-OPS-015` alone would therefore miss a key shared by the two sign-ins; a database test with the default windows covers it.
- Five attempts are all a case may make on one operator, so the sign-in cases of the conformance suite now share two.

## Open points
- No command unlocks an operator before the window ends.
- When a deployment lengthens a window, a counter already open keeps its old end, and `Retry-After` can be too short until the new window ends. The refusal itself is right. The statement is the authentication package's and serves every limit.
- Four modules repeat the answer to a missing rate-limit secret; `core/rate_limiting.py` could hold it.
- `tests/database/test_rate_limit.py` also counts in fixed windows, with nothing that keeps a test inside one.

## How to check
- `mise run services:test`, then `cd backend && uv run --locked pytest tests/database/test_operator_attempt_limits.py -m database`: what is counted and when, the end of a window, the limiter down, the counters apart.
- `mise run conformance`: `CONF-OPS-013` to `CONF-OPS-015` on the production image.
- Read first: `platform/operators/attempts.py`, then its two calls in `sign_in_routes.py`.

## Verification
- Red tests first: 12 failed because nothing was counted or refused. The arbiter had asked for two more before it approved them: that the two sign-ins share no counter, and that an attempt is counted before it is checked. It approved the changes to the existing conformance cases.
- Review: the behavior, quality and security reviews found nothing blocking. General review: done, findings in .agent-review/round-1/general-review.md (two P2, two P3). Of 14 findings the arbiter accepted 11, all minor, left two for later (the delay after a longer window, and the repeated answer) and rejected one: a database outage at the second step answers 500, which is the rule of ADR-0091. The 11 are corrected, and the arbiter approved the tests they change.
- The project's check, run on the commit before the one that adds this line: "every job of the fast check passed; left to GitHub's CI: dependencies,services,compatibility,image,image-scan,e2e (the smoke test ran)". It ran lint, types, the unit, frontend (175) and backend tests (1507), those of the authentication package (267), the schema, conformance (226 cases) and the end-to-end smoke test (5). The whole end-to-end suite did not run.
- Size: about 170 lines of code added outside tests, contract and documents; 150 lines of the operators' API document are generated.
