# feat(accounts): record the audit event of an account deletion that gives up

- **Task ID:** 2026-12-22-0125Z_none_account-deletion-failure
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 2 of 3 on feat/data-export, base feat/data-export
- **Feature flag:** none

## Context
The task that completes an account's deletion (C08, ADR-0072) now leaves a record when it gives up. When its last attempt fails or is aborted, it writes the audit event `account.deletion_failed` (ADR-0077, ADR-0052): no organization, the account as actor and target, no details, and the `operation_id` of the request. The event is written only while the deletion is unfinished, so a task whose account is already deleted writes nothing, and an attempt that will be retried writes nothing. If the event cannot be written, the error is logged and the original error is the one raised. The account stays blocked and the hourly resumption queues the completion again, which gives a new `operation_id`, so one event is written each time the task gives up. The authentication package gains `account_deletion_is_unfinished` for that check. The code is declared in the registry, in `contract/stored-formats.md`, and as `CASE-AUTH-038` in `contract/behavior-cases.md`.

## Decisions made during the work
- To confirm: the event has no details (`NoDetails`) and is not visible to customers, like the other two events of an account deletion; no reason is recorded, since the error message may hold personal data (ADR-0083). A closed list of reasons, as the export has, could be added later.
- To confirm: a last attempt aborted by the worker also writes the event, shielded from the cancellation; the tests include it. An earlier attempt that is aborted writes nothing: the queue retries an aborted job like a failed one while attempts remain (Procrastinate's worker asks the task's retry strategy for any `CancelledError`; ADR-0211), so it has not given up. The first version of this branch wrote the event on every abort, which a worker restart during a deletion would have turned into a false give-up; the review corrected it.
- To confirm: a failure while writing the event is logged and swallowed so the original error stays the one raised, unlike the export's give-up, which lets it propagate.
- To confirm: the earlier report `2026-12-17-2118Z_none_account-deletion` decided against this event, using the hourly resumption instead; the resumption stays, and the event now records each give-up. That earlier decision is reversed here, as ADR-0077 lists the code.
- To confirm: a small addition to the authentication package (`account_deletion_is_unfinished`), since `account_is_being_deleted` stays true after the deletion finishes.

## How to check
- `mise run services:test`, then `mise run test` (the tests of `backend/tests/database/test_account_deletion.py` named `CASE-AUTH-038`, and `backend/tests/test_audit_registry.py`).
- `mise run lint` and `mise run typecheck`.

## Verification
- Backend suite: 1169 passed; registry and package suites passed.
- `ci-check.sh`: see the loop's run on the branch.
- Arbiter at the red-test gate: rejected the first set because one test expected the recording error to replace the original one and the abort case was untested; both were corrected, and the corrected tests pass.
- Review: the design reviewer found no blocking finding; its minor findings were taken where cheap (a registry comment). The correctness review is reported below.
- Correctness review: no blocking finding. Its first minor finding (the map in `AGENTS.md`) was already addressed in this branch. The others are left as open points below.

## Open points
- A worker shutdown that cancels the task while the event of a last attempt is being written would replace the original error and lose the event; the resumption would then write a new one on its next give-up. The data export's give-up has the same window.
- The abort test raises `CancelledError` from the completion instead of cancelling a running task, so it shows the event is written on an abort but not that it survives a real cancellation.
