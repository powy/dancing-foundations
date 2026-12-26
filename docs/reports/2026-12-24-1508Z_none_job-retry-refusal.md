# fix(tasks): refuse to retry a failed job whose failure is final

- **Task ID:** 2026-12-24-1508Z_none_job-retry-refusal
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 7 of 7 on fix/blocked-sender-invitations, base fix/stalled-jobs-give-up
- **Feature flag:** none

## Context
An operator could retry any failed job. A failed email has its content erased and a failed data export has given its file up, so the retried job did nothing and was shown as succeeded.

A task now declares why its failed jobs cannot be retried, and `jobs retry` refuses them with that reason, in a preview too, writing no audit event. The email and the data export declare one. The failed jobs of every other task are still retried, and so is a stalled job of any task, since it has not failed. ADR-0074 no longer says that a canceled job can be retried: the queue engine does not allow it.

References: ADR-0219 (new, proposed, amends ADR-0074), ADR-0074, ADR-0052.

## Decisions made during the work
- To confirm: every failed email job is refused, even one that failed because the database did not answer, whose row is still `queued` with its address and content.
  A retry used to send that email; now no command sends or ends it, and the purge never removes it. The alternative, reading the row before refusing, needs a check per task (ADR-0219).
- To confirm: a task that declares nothing keeps the retry, as does a task this version does not know. The alternative, refusing unless a task declares that it can be retried, would touch every task.
- To confirm: the rule is in a new record, ADR-0219 (Proposed); in ADR-0074, which is accepted, only the retry row changes: the sentence on canceled jobs is corrected and points to it.

## Findings
- The operations command line did not import the workflows, so it could not know what the export declares. `known_tasks.py` is now the one list of modules with tasks, for the worker and the command line, and a test compares the two in processes of their own.

## Open points
- The report of 2026-12-24 on stalled jobs says an operator can run `jobs retry` on emails left `queued` by a job that failed before that change. That repair no longer exists. A command, or a periodic task, that ends the `queued` rows whose job has failed would close this.
- The periodic task can end a stalled job as failed between the command's last read and the engine's call. The engine then accepts the retry, and an email or an export runs again, does nothing and shows as succeeded. This existed before and lasts one round trip.
- ADR-0190 (Proposed) plans an operation that sends a failed email again, which the erased content does not allow.

## How to check
- `mise run services:test`, then `uv run --locked --directory backend pytest -m "database or not database" tests/test_operations.py tests/database/test_operations_cli.py`
- `mise run lint` and `mise run typecheck`

## Verification
- Red tests: approved by the arbiter; 5 failed for the missing behavior.
- Reviews: behavior, code quality and security reported no blocking finding. General review: done, findings in .agent-review/round-1/general-review.md (one P2 and one P3). The arbiter found nothing blocking: the refusal's wording, the place of the rule and a docstring were corrected, the P3 is documented, and letting the retry of a still `queued` email through was rejected as against the scope.
- Full check, on the commit before this line: `ci-check: every job of the fast check passed; left to GitHub's CI: dependencies,services,compatibility,image,image-scan,e2e (the smoke test ran)`. Database tests: 1416 passed; conformance: 215 passed.
