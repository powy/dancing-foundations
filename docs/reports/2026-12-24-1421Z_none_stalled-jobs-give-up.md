# fix(tasks): retry a stalled job by its own task's limit, then give it up

- **Task ID:** 2026-12-24-1421Z_none_stalled-jobs-give-up
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 6 of 7 on fix/blocked-sender-invitations, base feat/storage-quota
- **Feature flag:** none

## Context
A job whose worker died is retried by a periodic task, which used one limit of 3 for every task: an email, allowed five attempts, was failed after four, and a deletion, allowed seven, too. The job was then failed without its task ending what it leaves behind, so an email stayed `queued` and its address and content were kept past their retention.

A stalled job is now retried by its own task's limit. On the last attempt its task gives it up before the job fails: the email's row ends `failed` with its content cleared, the export is given up as `interrupted`, the account deletion writes `account.deletion_failed`, once. An aborted attempt of an email also ends its row, when it was the last or when the mail server's answer was known.

References: ADR-0218 (new, proposed, amends ADR-0080), ADR-0052, ADR-0077, ADR-0079; `CASE-JOBS-005` (new), `CASE-AUTH-038`.

## Decisions made during the work
- To confirm: ADR-0218 (Proposed) amends ADR-0080, which is accepted and keeps its text.
- To confirm: a task that declares no retries, or that the worker does not know, keeps the limit of 3.
  Its literal own limit would fail a purge interrupted by a deployment until the next day; ADR-0052 asks for recovery after a crash.
- To confirm: a stalled job is retried 10 times at most, whatever its task declares. No task reaches it today (the highest is 6).
- To confirm: when a give-up raises, the job is left for the next run, a minute later.
  The alternative, failing the job anyway, would keep an email's content or lose an audit event. A give-up that always raises keeps the job and its lock, with an error in the log each minute.
- To confirm: `account.deletion_failed` is kept to one per operation by locking the account's row and reading the log first. A unique index would need a migration.

## Findings
- The engine's `attempts` counts the attempts that ended: a running job with 4 is in its fifth.
- An abort during the read of the email, before the send, also left the row `queued`; so did an abort while the server's answer was being recorded, which made the retry send the email twice.

## Open points
- An SMTP call runs in a thread that an abort does not stop, so an email of a last attempt can be recorded as `failed` and still be delivered. Plain SMTP is refused in production; the production adapter has to settle it.
- A worker that comes back after 30 seconds without a heartbeat can find its export given up: the person requests it again. Closing this needs a token checked at each write.
- Emails already left `queued` by a job that failed before this change are not repaired: an operator can run `jobs retry` on each.
- `test_a_job_of_a_live_worker_is_not_retried`, unchanged here, failed once with eight test processes in parallel, then passed five times out of five alone. The probable cause is its stand-in worker, whose only heartbeat must be under 5 seconds old when the sweep runs.

## How to check
- `mise run services:test`, then `uv run --locked --directory backend pytest -m "database or not database" tests/database/test_stalled_jobs.py tests/database/test_email_outbox.py tests/database/test_account_deletion.py tests/database/test_data_export.py`
- `mise run lint` and `mise run typecheck`

## Verification
- Red tests: the arbiter refused the first version (two missing cases, one over-specified test, one sentence of the contract), then approved; 11 tests failed for the missing behavior. The two tests of the corrections failed first and were approved too.
- Reviews: behavior, code quality and security reported no blocking finding. General review: done, findings in .agent-review/round-1/general-review.md (three P2: one fixed, two downgraded by the arbiter to the first two open points). Five minor findings were fixed; three were rejected: removing the limit of 10, an assertion written as elsewhere in the project, and an older test's setup.
- Size:  21 files changed, 716 insertions(+), 62 deletions(-) before this report, above 400 lines because of the tests;  9 files changed, 199 insertions(+), 46 deletions(-) of it is code.
- Full check, on the commit before this line: `ci-check: every job of the fast check passed; left to GitHub's CI: dependencies,services,compatibility,image,image-scan,e2e (the smoke test ran)`. Database tests: 1409 passed.
