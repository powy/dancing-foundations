# fix(accounts): end the invitations of an account an operator blocks

- **Task ID:** 2026-12-23-2205Z_none_blocked-sender-invitations
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 1 of 7 on fix/blocked-sender-invitations, base main
- **Feature flag:** none

## Context
An operator's block ended the sessions and the links of an account but left the invitations it had sent, and the link of an invitation was accepted whatever the status of its sender's account. Whoever held an admin's session could invite an address of their own, and join the organization after the block. The block now revokes the open invitations the account sent, in every organization and in its own transaction, and the command answers how many in `invitations_revoked`, apart from `sessions_removed`. An invitation whose sender's account is not active is neither read nor accepted. Unblocking brings none back: it revokes what is still open. The rule is written in C11 and is CASE-ORG-048 of the behavior cases. References: C11, ADR-0074, ADR-0077.

## Decisions made during the work
- To confirm: unblocking also revokes the invitations still open. An account blocked before this change has some, and an invitation written while the block runs can be committed just after it; the unblock would give both back. Alternative: revoke at the block only.
- To confirm: these revocations write no `membership.invitation_revoked` event; the trace is `ops.account_blocked` or `ops.account_unblocked`, which customers do not see, so the owners of an organization find the invitation gone with no line on the Activity page. An account's deletion already works this way. Alternative: one event per invitation, with the operator as actor.
- To confirm: the status of the sender's account is read from the authentication package's `accounts` table, not through `platform/accounts/api.py`: that module already imports the organizations, so the import would be a cycle (ADR-0003). Alternative: add the status to the package's `AccountView`.
- The sender's account is read without a lock. A block locks the account, then the invitations; locking them in the other order at an acceptance could deadlock. The invitation's row puts the two one after the other, which a test proves.

## Open points
- A sending already under way when the block runs is not seen by the block, because a block of work asks for the membership again and not the session (AGENTS.md, Organizations). Its invitation is refused while the account is blocked and revoked at the unblock; it is not in the number the block answers.
- Reading a link makes two statements: at the instant of an unblock it may show once an invitation that was just revoked. Accepting it is refused.
- A block and the deletion of an organization that holds several open invitations of the account lock them in no stated order: PostgreSQL may cancel one of the two, which is then run again. The account's deletion had the same pattern before. An order in `revoke_invitations_sent_by` and `delete_organization` would end it, and that first function would then fit better in `invitations.py`.

## How to check
- `mise run services:test`, then from `backend/`: `uv run --locked pytest tests/database/test_operations_cli.py tests/database/test_invitations.py -m ""`.
- By hand, in development: invite an address, run `uv run --directory backend python -m app.operations --json accounts block <the sender's id> --operator <name> --reason "a test" --dry-run`, then without `--dry-run`: the first answers the number and changes nothing, after the second the link is refused.

## Verification
- The tests were seen failing before the code: the link was read and accepted (`200`, `200`) and no invitation was revoked. The arbiter approved them at the red-test gate; its four suggestions were applied.
- The test of a block and an acceptance at the same time passes with the invitation's lock removed, since the statement that closes the invitation checks again that it is open; it fails when both are removed (the database's constraint then refuses the row).
- Review: no blocking finding from the behavior, code quality and security reviews. The arbiter ruled the general review's P1 and P2 minor and for later. Six minor findings were corrected: the name of the sessions' count, the test of a block and an acceptance at the same time, and four on wording.
- General review: done, findings in .agent-review/round-1/general-review.md (its two findings are the first two open points)
- Lint, types, the unit, frontend and database tests, the schema, conformance and the end-to-end smoke test pass (1352 tests in the database job). Last line of the check, run on the branch before this line was added: "every job of the fast check passed; left to GitHub's CI: dependencies,services,compatibility,image,image-scan,e2e (the smoke test ran)".
- Size: 11 files, 233 lines added and 30 removed, without this report.
