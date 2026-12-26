# feat(backoffice): let an invited operator accept and enroll an authenticator

- **Task ID:** 2026-12-24-2140Z_none_operator-invitation-acceptance
- **Spec / slice:** docs/specs/BKO-backoffice.md, slice BKO-S1 (part: an invited operator accepts with the emailed link and the enrollment code)
- **Ticket:** none
- **PR:** none yet · Stack: 4 of 82 on feat/operator-second-factor-functions, base feat/operator-conformance-code
- **Feature flag:** none

## Context
An operator could be invited and had no way to accept. Three routes under `/api/operator/auth` now do it (BKO-R7, ADR-0116). The acceptance takes the token of the emailed link and the enrollment code together, uses both up and sets the password. The person is then shown an authenticator secret, and a first code of it makes the operator active and shows ten recovery codes, once. The link alone and the code alone are refused with one same answer, and neither works twice.

Between the first call and the last, the browser holds an enrollment and not a session: a cookie of its own that opens the authenticator's two addresses for 30 minutes. Until the last call the operator cannot sign in.

The operators' API is an application of its own, `app/backoffice.py`, which the public one never serves (ADR-0114). It has its own document, `contract/openapi-operator.json`, and its first cases in the conformance suite, which run on a production process at its own address. It needs a new secret setting, `APP_OPERATOR_TOTP_KEY`, the key that encrypts the authenticator secrets: in production it does not start without it.

One migration gives the application's role the rights the enrollment uses, on the columns it writes only. It adds no table and no column. No command starts the new process yet, there is no page, and signing in is not built.

## Decisions made during the work
All are recorded in BKO-D44 of the spec.
- To confirm: the enrollment takes three calls and a 30-minute cookie, so a page reloaded or a code mistyped does not cost the person a new invitation. Alternatives: one call that takes everything, where a secret must be shown before the server knows who asks; a session marked incomplete, which every later route would have to refuse.
- To confirm: the enrollment's token hash replaces the link's in `operator_invitations.token_hash`. Alternative: a column or a table, for a state that lives 30 minutes.
- To confirm: an enrollment left unfinished needs a new invitation, since both secrets are used up by the acceptance. The command that gives one, `operators reset`, does not exist yet.
- To confirm: the setting `APP_OPERATOR_TOTP_KEY` holds one key. Each stored secret names its key, so a list for a rotation can come later. Alternative: accept several keys now, with no rotation to use them.
- To confirm: the authenticator's addresses answer `401 operator_session_required` when no enrollment is open. Alternative: a public code of its own, `enrollment_required`.
- To confirm: the audit codes are `access.operator_invitation_accepted` and `access.operator_enrolled`, in the form of the existing codes, where ADR-0116 writes `access.operator.*`.
- To confirm: the refused attempts of an enrollment are not audited yet, though ADR-0116 rule 14 asks for them: they come with the attempt limits (BKO-R8), since events with no limit could fill the log.
- To confirm: the acceptance has no attempt limit of its own. Its secrets are 256 and 120 random bits, so trying values at random finds nothing.
- To confirm: the conformance suite calls a production process and computes the codes from the secret the enrollment shows, the question BKO-D43 left open. Alternative: a `development` process with the fixed secret, which gives up the checks of production there.

## Findings
- Inviting an operator in the conformance suite starts the command line in a container: about 15 seconds each while the whole suite runs. The four cases that invite have a limit of 90 seconds.
- FastAPI keeps each included router apart, so the list of an application's routes does not show the paths by itself: the test that compares the two applications opens each router.
- `CONF-AUTH-013` failed once, with `401` where it expects `429`: its sign-ins fell on both sides of a minute, where the limiter starts to count again. The neighboring cases already waited for a fresh window; the two cases of `CONF-AUTH-013` now do too. The limiter is unchanged.

## Open points
- Until `operators reset` exists, an operator whose enrollment was not finished keeps their address and cannot be invited again. That command must also end an open enrollment and remove its password.
- The host-name check, the `Sec-Fetch-Site` rule and `no-store` on every operator answer (ADR-0114 rules 3, 5 and 8) come with the backoffice's process (BKO-S2), as does the generated client of the operators' document.
- Whoever loses the key of the authenticator secrets makes every operator's authenticator unusable. `docs/operations.md` says how to keep it.

## How to check
- `mise run services:test`, then `cd backend && uv run --locked pytest tests/database/test_operator_enrollment.py tests/database/test_operators.py tests/test_backoffice.py -m "database or not database"`: the expiry, the stored rows, the audit events, two requests at once, the rights, the two applications.
- `mise run conformance`: `CONF-OPS-001` to `CONF-OPS-005` on the production image, from the invitation email to the recovery codes.

## Verification
- Red tests first: 18 failed on the unwritten functions. The arbiter approved them after six changes, among them the secrets of two open invitations crossed, an operator suspended during the enrollment, and each address tested alone after the 30 minutes. It also approved the changes to existing tests: the rights, the audit codes, the documents read for the problem codes, the head revision, the client awaited, and the pattern that finds the cases' titles.
- Review: the behavior review had no blocking finding, the quality and security reviews had one each. General review: done, findings in .agent-review/round-1/general-review.md (two P2, one P3). The arbiter accepted all 13 findings, one as blocking: the job that runs the base's tests on the new schema would have failed on the new rights. All are corrected in one round, two of them by recording the choice in BKO-D44.
- The project's check, run on the commit before the one that adds this line: "every job of the fast check passed; left to GitHub's CI: dependencies,services,image,image-scan". It ran lint, types, the unit, frontend (175) and backend tests (1460), those of the authentication package (266), the schema, the base's tests on the new schema (1385), conformance (215 cases) and the whole end-to-end suite (24). The run before it failed on `CONF-AUTH-013` alone (Findings); the arbiter approved that correction.
- Size: about 680 lines of code added outside tests, contract and documents, of which about 100 are moved, and about 500 generated. It is above 400 because the first route of the operators' API brings its application, its document and its process in the conformance stack; the shared start of a process is moved in a commit of its own.
