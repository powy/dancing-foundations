# feat(auth): delete an account, blocked first and completed by a task

- **Task ID:** 2026-12-17-2118Z_none_account-deletion
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 74 of 83 on build/services-and-roles, base feat/item-attachments
- **Feature flag:** none

## Context
A person can delete their account from the profile page (C08, ADR-0072, ADR-0070). `POST /api/account/delete` needs a recent proof of identity and refuses with `409` while the account is the only owner of a team organization that has other members. In one transaction it makes the account `being_deleted` (sessions and links deleted, sign-in refused by every service of the authentication package), revokes the invitations the account sent, writes the audit event `account.deletion_requested` and queues the task `platform.accounts.delete_account`; the answer is `202` with the cookie cleared. The task, in transactions that each commit, deletes the personal organization and the teams the account alone belongs to with what the features hold for them, takes the account out of the other organizations, queues the removal of the objects of its files, deletes its idempotency keys, profile, settings and terms acceptances, then has the package delete the sign-in methods, credentials, sessions, tokens and factors, replace the address by `deleted-<id>@invalid`, set `deleted_at`, and write the confirmation email to the address the account had, with the event `account.deletion_completed`. Every step can run again with no further effect, and a periodic task queues the completion again for an account that stayed blocked. The `accounts` row stays, so `created_by` stays valid. A migration grants the application role `DELETE` on `profiles`, `account_settings` and `terms_acceptances`. The profile page gains the deletion form. Cases `CASE-AUTH-023` to `CASE-AUTH-026` and `CONF-AUTH-029` are added to the contract.

## Decisions made during the work
- To confirm: the confirmation email is queued by the last step, in the transaction that reads the address and anonymizes it, not at request time as ADR-0041's wording says (its outbox row stores the address when the deletion was requested).
  - Why: C08 says it is sent once the deletion is done, and one transaction writes it exactly once even if the task runs twice. Alternative: queue at request with a delayed send. Logged as a decision.
- To confirm: when the last owner of an organization has gone and somebody joined after the request, the earliest member becomes owner (event `membership.role_changed`, actor type `system`, with the role held before). Alternatives: fail and retry for ever, or refuse new members during a deletion. Logged.
- To confirm: no grace period or cancellation (optional per project in C08), and no `account.deletion_failed` event (ADR-0077): a task that gives up is queued again hourly instead, which needs no catch-all. Logged.
- To confirm: the route is `POST /api/account/delete` (as `POST /api/orgs/{id}/delete`), answers `202`, and the page asks for the password again whatever the age of the proof.
- To confirm: the orchestration is in `workflows/account_deletion.py` since it needs the features' cleanups; the list moved to `workflows/organization_cleanups.py`, shared with the organization's deletion route.
- To confirm: the worker needs `APP_PUBLIC_URL` (it writes the confirmation); a request is refused with `503` without it, and the end-to-end stack's worker now has it.
- To confirm: invitations sent to the deleted address are not touched; they follow their own retention (30 days after expiry or acceptance).
- To confirm: the terms acceptances are deleted with the account, although C09 makes them part of the data export; the export will read them before.
- The red-test gate: the tests were written with the code, not before it, so the arbiter did not approve red tests.
- Correction (2026-12-18): CI's compatibility job ran the base's test of the application role's rights on the account tables, which this branch changes on purpose (`DELETE`, ADR-0081): `test:main-on-new-schema` deselects it, like the tests already in its list.
- Correction (2026-12-18): CI's git hook tests failed three times on this branch, with Git crashing inside the secrets scan of the pre-commit hook. The hook ran its jobs side by side, so the secrets scan read the staged change while a fixer re-staged files; the larger the configuration the tests copy, the likelier the overlap. The fixers now run as a parallel group, and the secrets scan after it (`lefthook.yml`).

## Findings
- The worker of the end-to-end stack had no public address, so the first run of the new end-to-end test showed the task failing and retrying; found by that test.
- The review found that a task which gives up left the account blocked with no way to ask again (fixed by the periodic resumption), that an invitation could be accepted between the block and the cleanup (fixed: revoked in the blocking transaction), and that the audit event of a promotion hard-coded the role held before (fixed).

## Open points
- The address stays in invitations addressed to it and in outbox rows for their retention period.
- A member whose account is being deleted still counts as a member, so a last owner may get `409` until that deletion finishes (up to the task's retries).
- The task needs file storage configured, like the organization's: without it the removal of the objects fails and is retried.
- A release that adds a task needs the worker deployed before the API, or the new job fails on an old worker until it is replaced; the periodic resumption then queues it again.
- The data export refusing once access is revoked, and the warning of inactive accounts, belong to other items.

## How to check
- `mise run services:test`, then `mise run test`, `mise run test:unit`, `mise run lint`, `mise run typecheck`, `mise run test:web`, `mise run e2e`.
- `backend/tests/database/test_account_deletion.py` holds the cases `CASE-AUTH-023` to `CASE-AUTH-026`; `e2e/tests/account-deletion.spec.ts` deletes an account from the page, sees the password refused, and reads the confirmation in Mailpit; `conformance/auth/account-deletion.test.ts` holds `CONF-AUTH-029`.

## Verification
- `mise run test`: 1146 backend tests and 182 of the package pass; the coverage check of the cases passes. `mise run test:unit`: 744 backend, 616 scripts and 182 package tests pass. `mise run test:consumer`: 11 pass.
- `mise run lint` and `mise run typecheck` pass; `mise run check:schema` passes. `mise run lint:migrations` refuses an older migration of the stack (the rate-limit counters' `INTEGER` column), not this change's, which passes.
- `mise run test:web`: the new tests pass; the 8 tests of `tests/rules.test.ts` that run dependency-cruiser fail with and without this change, because the pinned TypeScript 7 is not readable by it.
- `mise run e2e`: 21 Playwright tests pass in chromium, firefox and webkit's configuration, 3 stack tests pass, on the final commit.
- Review: a correctness and a risk reviewer ran one round; the blocking findings (a task that gave up, the wrong role in the audit event, the missing rollback tests) were fixed, as were the invitation and the file-object ordering; the remaining findings are in the open points. No blocking finding is open.
