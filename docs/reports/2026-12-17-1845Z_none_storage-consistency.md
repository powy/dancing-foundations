# feat(backend): keep the file rows and the stored objects consistent

- **Task ID:** 2026-12-17-1845Z_none_storage-consistency
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 72 of 83 on build/services-and-roles, base test/e2e-backfill
- **Feature flag:** none

## Context
A file is a row and an object, and no transaction covers both, so ADR-0059 makes every failure recoverable by tasks. This change builds them. The cleanup moves a `pending` upload that stayed so for 24 hours (counted from the claim of its content, else its creation) to `deleting`; it uses the same atomic move an upload makes to become `ready`, so of a slow upload and the cleanup exactly one wins, and an upload that loses removes the object it wrote. The deletion task removes the objects of every `deleting` row (final and staging keys), then the row. The reconciliation lists the storage and counts the objects no row names and older than a grace period; it deletes nothing. The three are periodic tasks of the worker; the task interface gained an optional schedule for them. The command `python -m app.storage_check` writes, reads, copies, lists, signs and deletes one small object to prove a storage works, and is listed in `contract/commands.md`. The delay and the grace period are constants of the retention registry, and the entry of `files` there now names the tasks. Behavior cases `CASE-FILES-008` to `011` are added. Deleting a team organization now queues, in its transaction, a task that removes everything stored under its prefixes, since its rows leave with it and none is left to mark. The storage the settings name is now created by one function the API, the worker and the command share.

## Decisions made during the work
- To confirm: the tasks are periodic sweeps (cleanup hourly, deletion every five minutes, reconciliation daily at 04:27) and nothing enqueues a job at the moment of a deletion; a deleted file's object therefore lives up to five minutes longer. Alternative: enqueue a job in the marking transaction as well. Logged in agent-log.
- To confirm: the reconciliation's result is logged (a warning when above zero) and returned as a report; there is no health report to show it in yet (ADR-0074). Alternative: store the last count in a table. Logged in agent-log.
- To confirm: the stale delay and the orphan grace period are both 24 hours, as ADR-0059 and ADR-0079 say, and are constants in `core/retention.py`. `files` stays a `Permanent` entry of the registry, since only its `pending` rows have a delay; the lifecycle text says so.
- To confirm: the age of an upload is counted from the claim of its content when there is one, so an upload that began just before the deadline is not cut off; the atomic move still decides any race.
- To confirm: an object under `staging/` belongs to a `pending` or `deleting` row only; one beside a `ready` row is counted as an orphan (a late write nothing serves). Objects under `check/` left by a failed `storage_check` are counted too.
- To confirm: the immediate removal of a refused upload's objects stays in `transfers._abandon` beside the task; both are safe to repeat.
- To confirm: an organization's objects are removed by a job holding its identifier (the other form ADR-0059 allows), because the `files` rows must go in the same transaction as the organization (a plain foreign key). An upload still in progress when the organization is deleted may write an object afterwards; the reconciliation counts it.
- To confirm: the command is named `storage_check` (`-m app.storage_check`) and added to the required commands table; exit 1 for a failed step or no storage, 2 for a wrong argument.
- To confirm: no deletion command for orphan objects is built (ADR-0059 describes a manual operations command); the item's scope says reconciliation counts without deleting.

## Open points
- The deletion task and the cleanup read the storage the settings name, which is the local disk only; they will work with S3 once its settings exist (not part of this item).
- The reconciliation lists the whole storage in one run; for a very large bucket a run may be long. It holds no transaction while listing.
- The direction "a `ready` row with no object" is not scanned (it would cost one request per row); a download of such a file already logs an error and answers 404.
- A task's abort request (ADR-0080) is not checked between batches; each run is bounded to 100 batches.

## How to check
From a fresh checkout of the branch: `mise run setup`, `mise run lint`, `mise run typecheck`, `mise run test:unit`, `mise run services:test` then `mise run test`. Then, with `APP_STORAGE_DIRECTORY` set, `python -m app.storage_check` (run it in `backend/` with `uv run`).

## Verification
- `mise run lint` and `mise run typecheck`: clean. `mise run test:unit`: 615 backend tests passed before the review fixes. `mise run test` after them: 1127 backend tests and 182 of the authentication package passed.
- New tests: 9 database tests (`test_file_consistency.py`, both outcomes of the race between a slow upload and the cleanup, the deletion, the reconciliation) and 7 for the command.
- Not run: `mise run conformance`, `mise run test:storage` (no route changed, the S3 code is untouched), `mise run lint:migrations` (no migration).
- Red-test gate: the tests were written with the code and not submitted to the arbiter.
- Review (one round, a correctness reviewer): one blocking finding, fixed: the deletion of an organization left its objects for ever (now a queued task, with a test). Fixed too: one undeletable object no longer blocks the other deletions (the row goes to the back of the queue and the failure is raised after the batch); the reconciliation checks an object still exists before counting it; `storage_check` tries every deletion; the test of the race now runs the deletion task between the cleanup and the last bytes; a docstring claiming the queueing lock stops overlapping runs was corrected. No second round was run.
