# feat(accounts): warn and delete inactive accounts, and run every purge of the retention registry

- **Task ID:** 2026-12-22-0230Z_none_inactive-accounts
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 3 of 3 on feat/data-export, base feat/account-deletion-failure
- **Feature flag:** none

## Context
An account with no sign-in and no use for two years is now warned by one email, in the language of its settings, that says the day it will be deleted; thirty days later, if it still shows no activity, it is blocked and its deletion is queued exactly as the route does, so the existing task finishes it (C08, ADR-0079). The only owner of an organization that has other members is neither warned nor deleted this way, and signing in, or using a session once a day, cancels the warning. The authentication package now writes `accounts.last_active_at` (a sign-in, then at most daily) and empties `inactivity_warned_at`; both columns existed and were never written. The retention registry declared six purges that nothing ran: the email outbox, the invitations, the sessions, the authentication tokens and the two logs. Each is now a daily periodic task that deletes in batches, one short transaction per batch, only what its condition allows (a queued email, an open invitation, a usable session or token is never selected). The outbox is purged through a database function, so the application role still cannot delete from it, and the logs go through their existing functions. A test fails when a table declared with a delay has no scheduled task, and the registry entries name their tasks.

## Decisions made during the work
- To confirm: accounts whose `last_active_at` is empty (every account that exists today) are dated at the first run of the warning task, so their two years start then. Counting from `created_at` would warn people who use the application at once, and a backfill migration is refused by ADR-0075. Alternative: coalesce to `created_at`. Logged as a decision.
- To confirm: the deletion requested by inactivity reuses `account.deletion_requested` with the system as actor and no details, and the warning has no audit event. No new code or label is needed and the actor tells it from a request. Alternative: dedicated codes. Logged as a decision.
- To confirm: the two delays (`INACTIVE_ACCOUNT_DELAY`, `INACTIVITY_WARNING_DELAY`) are constants of `core/retention.py`, like the other registry delays, not settings. Logged as a decision.
- To confirm: the purge tasks do not record their last success for the diagnostics command (ADR-0079 point 7), as the existing purges do not and ADR-0074's command does not exist. Logged as an assumption.
- To confirm: the outbox purge is a `SECURITY DEFINER` function taking a batch size and a retention in days, rather than a `DELETE` right on the table, so the existing test that the application role cannot delete from `email_outbox` stays true and a queued email can never be removed.
- To confirm: the warning gives the deletion day as a UTC date (`YYYY-MM-DD`) without saying UTC, and the deletion runs at 05:43 UTC that day, so a person west of UTC may find the account gone the evening before the date it names. Alternative: delete one day later, or write "UTC" in the text.
- To confirm: the 30 days count from the warning being recorded, whether or not its email was sent. If a project's mail server is down for a month, its inactive accounts are deleted with no notice received. Alternative: count from the outbox row's `finished_at`. Needs a product decision.
- To confirm: the warning email is a new text in `contract/emails/` with its French draft translation (`languages.json` still says `draft, not reviewed`).

## Open points
- A sign-in that is already past its password check when the account is blocked can still insert a session for it (the sign-in reads the account's status, hashes with no transaction open, then writes). This gap exists for the deletion on request too; the account is deleted anyway and the session is useless. Locking the account row in `start_session` would close it.
- `start_activity_measure` runs at the start of each warning run; it can be removed once no account has an empty `last_active_at`.
- Reviewers noted small duplications left as they are: the periodic tick arguments model exists in three places, the three older purges in `operations.py` could use the new `purge_in_batches` helper, and the steps after blocking exist in both the route and the workflow.
- Not built: a test per purge of its last-success record, the paging test of the warning run with more accounts than a batch.

## How to check
From a fresh checkout of the branch: `mise run services:test`, then `mise run test` (the purges are in `backend/tests/database/test_purges.py`, the inactivity in `test_inactive_accounts.py`, the schedule test in `backend/tests/test_queue_schedules.py`), `mise run test:unit`, `mise run lint`, `mise run typecheck`, `mise run check:schema`.

## Verification
The full project check (`ci-check.sh`) was run on the branch; its result is in the answer of the task. Before it, the new database tests (15 in `test_purges.py` and `test_inactive_accounts.py`), the schedule, outbox and migration tests (55 in all) and the package's unit tests (185) pass, and lint and types are clean. The `arbiter` reviewed the tests: it approved the inactivity, schedule and activity tests and asked to change one case of the purge tests, an old open invitation that was not old; that is fixed. `reviewer-correctness` found two blocking problems (the existing outbox privilege test failed and the schema snapshot was stale), both fixed by the function and a regenerated snapshot, and minor races: the invitation purge against a resend (the selection now skips locked rows) and a lock order between reading a session and blocking an account (the activity is now written first); the sign-in race, the unsent warning and the UTC date are listed above. `reviewer-design` found no blocking problem; its minor points are in the open points, except the missing public address guard of the deletion task, which is added.
