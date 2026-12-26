# feat(backoffice): reset an operator's access from the command line

- **Task ID:** 2026-12-25-2358Z_none_operator-reset-command
- **Spec / slice:** docs/specs/BKO-backoffice.md, slice BKO-S1 (part: the command that resets an operator's access)
- **Ticket:** none
- **PR:** none yet · Stack: 9 of 82 on feat/operator-second-factor-functions, base feat/operator-own-credentials
- **Feature flag:** none

## Context
An operator who lost their password, or their phone and their recovery codes, had no way back: neither is ever reset by email (ADR-0116, rule 9). An operator whose invitation had expired could not be invited again either, since their address was taken.

The command `operators reset --email ADDRESS` answers both. In one transaction it ends everything the operator signs in with (password, authenticators, recovery codes, sessions, unfinished sign-ins, earlier invitations) and starts a new invitation: the link goes by email, the enrollment code is shown once in the command's answer (BKO-R5, BKO-R7). The operator keeps their role, name and language, and the reset leaves an audit event.

A migration gives the application role the right to delete a password hash, the only right that was missing. The command must run after it.

## Decisions made during the work
The reasons and alternatives are in BKO-D50 of the spec.
- To confirm: a suspended operator is refused, since a reset would let them back in without saying so. Nothing suspends or reactivates an operator yet.
- To confirm: the last active `lead` can be reset, although nobody can suspend or demote them. It is their only way back, and until they enroll again no active `lead` is left.
- To confirm: an operator who is still `invited` can be reset. It is how an expired, lost or unfinished invitation starts again.
- To confirm: the operator receives the usual invitation email, which does not say that their access was reset. The guide asks whoever runs the command to tell them.
- To confirm: the command names the operator by address, since no command lists the identifiers. The service behind it takes the identifier, for the backoffice's own operation later.
- To confirm: the earlier invitations are deleted, not marked as revoked. The audit log keeps the trace.
- To confirm: the attempts already counted stay counted, so an operator refused after five attempts still waits for the end of the 15 minutes.

## Findings
- An enrollment is open for 30 minutes while its operator is `invited`. A reset makes them `invited` again, so the cookie of an enrollment finished a few minutes before would have opened a new one. That is why the accepted invitations are deleted too.
- An acceptance under way holds the invitation and has yet to write the password. A full lock on the operator's row would have deadlocked it with the reset, so the reset takes the lock that lets other rows refer to it.
- A step of an enrollment that waited for a reset did not see that its invitation was gone. It now reads it again once it holds the row.
- Two cases of the conformance suite, `CONF-OPS-001` and `CONF-OPS-002`, stop at 90 seconds. The first takes about 75 on an idle machine; both failed once while other checks ran beside the suite.

## Open points
- An email of an earlier invitation that is being sent again after a failure can arrive after the new one. Its link is refused. Canceling it needs a link between a queued email and what it is about, for every email of the application.
- As for `operators create`, the link does not leave production until the adapter of an email provider exists.

## How to check
- `mise run services:test`, then `cd backend && uv run --locked pytest tests/database/test_operator_access_reset.py -m database`: what a reset deletes, whom it refuses, and what happens at the same time as a sign-in, an enrollment or another reset.
- `mise run conformance`: `CONF-OPS-024` on the production image. The old session, password, authenticator and recovery code are refused, also once the operator is active again.
- Read first: `platform/operators/access_reset.py`, then `_enrolling_operator` in `enrollment.py`.

## Verification
- Red tests first: the tests of the reset failed on stubs. The arbiter asked for one more, a sign-in under way when the reset starts, and approved them with it.
- Three deliberate faults (a full lock, no lock, no second read of the invitation) each made a test fail.
- Review: one blocking finding, corrected: three database test files still named the previous migration. Of the six minor ones, four are corrected, the delayed email is an open point, and one was rejected (the service that takes an identifier, which BKO-D50 records). General review: done, findings in .agent-review/round-1/general-review.md
- Size: 1,085 lines added before this report, above the usual 400: about 340 in the backend's code and migration, 720 in tests, the rest in the contract and the guides. The overlaps with a sign-in, an enrollment and another reset take most of the tests.
- The project's check, run on the commit before the one that adds this line: "every job of the fast check passed; left to GitHub's CI: dependencies,services,image,image-scan,e2e (the smoke test ran)". It ran lint, types, the unit, frontend (175) and backend tests (1622), those of the authentication package (267), the schema, the base's tests on the new schema (1552), conformance (235 cases) and the end-to-end smoke test (5). The whole end-to-end suite did not run.
