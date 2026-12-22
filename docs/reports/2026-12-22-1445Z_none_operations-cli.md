# feat(operations): add the operations command line and its documentation

- **Task ID:** 2026-12-22-1445Z_none_operations-cli
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 1 of 2 on feat/operations-cli, base main
- **Feature flag:** none

## Context
Production needs to inspect and repair the application without hand-typed SQL (ADR-0074, brief Stage 7). The branch adds `python -m app.operations` with jobs, accounts, organizations and files commands, `python -m app.diagnostics` (one health report whose checks are independent and time-limited) and `python -m app.check_configuration` (what a production deployment still lacks, with no value printed). A command that changes something needs a declared operator and a mandatory reason, prints its plan, asks for confirmation (`--yes` for a script) and previews with `--dry-run`. The services take an explicit operator context and write their `ops.*` audit event in the action's own transaction. `docs/operations.md` documents the rules, the catalog, each command's guarantees, the exit codes and what to run in the situations of ADR-0074; the way to launch the commands on production is left to fill in once the host is chosen. The two commands every backend must have are added to `contract/commands.md` with their JSON shapes, and the new audit codes to `contract/stored-formats.md`. The account's own deletion route and the operator command now share the steps that start a deletion.

## Decisions made during the work
- To confirm: the commands use `argparse`, not Typer as ADR-0074 says. The three existing commands use `argparse`, Typer is not a runtime dependency, and `contract/commands.md` runs every command as `python -m <module>`. Alternative: add Typer to the image and port the three. Recorded as ADR-0214 (Proposed) and in the agent-log; if rejected, only the parser of `app/operations/cli.py` changes.
- To confirm: a job's retry or cancel writes its audit event first, in its own transaction, as `ops.job_retry_requested` or `ops.job_cancel_requested`, then calls the engine. The queue's tables are the engine's and its functions use their own connection, so one transaction cannot hold both (ADR-0074 point 3 allows requested versus completed). The alternative, the engine first, can leave an effect without a trace. A trace without an effect is possible and the command says what the engine did; the engine's refusal is not written to the log (no `result` event yet).
- To confirm: blocking uses the status `blocked` the accounts table already allows, with no change to the authentication package: every service of the package refuses a status other than `active`. Blocking also deletes the account's pending links. `accounts start-deletion` refuses a blocked account (unblock first), because starting a deletion from `blocked` needs a package change.
- To confirm: the operator is a handle the person declares, stored in the event's details with `identity: declared`; the actor type is `operator` and `actor_id` stays empty. The reason is free text, 3 to 500 characters, the operator being told to write no personal data in it. Alternative: a registry of operator accounts, which belongs to the backoffice work (BKO).
- To confirm: a retry is allowed for a failed job or a stalled running one that nobody asked to abort, and never for a canceled one (the engine does not retry them); ADR-0074's table says "failed or canceled". The engine does not check whether a worker is alive, so the command reads the job again right before the call and a worker taking it within one round trip is not seen (documented in `docs/operations.md`).
- To confirm: the diagnostics' "recent errors" are the latest failed jobs by identifier and task, not trace identifiers, because no request error is stored anywhere but the logs.
- To confirm: the legal-placeholder check of the configuration (C09) is not built, since the legal pages are not; and `check_configuration` does not recognize the committed development secrets (the secret scan covers them).
- To confirm: `app.operations`, `diagnostics.py` and `check_configuration.py` sit outside the layers of the import contract, like `seed.py` and `storage_check.py`; nothing forbids a platform module from importing them.

## What was tried
A Typer parser was not tried (see the first decision). Retrying inside one transaction with the audit event, by giving the engine the session's connection, was left out: the engine's retry and cancel functions open their own, and a connector that shares a session's connection would be new infrastructure for six rarely-used commands.

## Findings
- ADR-0074's retry table says a retry is allowed from failed or canceled; the engine's `retry_job` function accepts `doing` and `failed` jobs only, and accepts a `doing` job whatever its worker is. The command adds the stalled and abort conditions itself.
- A job asked to abort that is retried goes to `failed`, not `todo`, and a second retry violates a check constraint of the queue's table: the command refuses such a job before the audit event is written.
- The engine's function that cancels a job never raises: it returns whether it changed the job, so a refusal is a plain outcome and an exception there is an outage.

## Open points
- The operators' own commands of the backoffice (`operators create`, `operators reset`, set maintenance, run a periodic task now) are not built: CTR-S12 stays open for them.
- Not built and listed in `docs/operations.md`: canceling a running job, webhooks (reception is not built), the re-application of deletions after a restore, deleting orphan objects, and finding an organization by name.
- Deleting a blocked account without giving its sign-in back, and forcing a password change before an unblock, need a change of the authentication package.
- `check_outbox` in diagnostics is informational; no threshold turns an old backlog into a warning.
- The names `Done`, `WrongStatus` and `NoSuchAccount` in the accounts' interface are generic; the three `operations.py` files of the platform modules share a name with the queue's upkeep module `platform/tasks/operations.py`.

## How to check
From a fresh checkout of the branch, with `mise run setup` done:
- `uv run --directory backend python -m app.check_configuration` lists what production lacks; `uv run --directory backend python -m app.diagnostics --json` prints the health report of the development database.
- `uv run --directory backend python -m app.operations accounts find --email demo@example.org`, then `… accounts block ID --operator you --reason "trying it" --dry-run` shows the plan and the preview and changes nothing; without `--dry-run` it asks for `yes`.
- `uv run --directory backend python -m app.operations jobs list --failed`.
- `mise run test:unit`, then `mise run test` (the database tests of `backend/tests/database/test_operations_cli.py` and the account deletion tests, which now run through the shared deletion function).
- Read `docs/operations.md`.

## Verification
The full project check (`ci-check.sh`: lint, typecheck, unit, backend integration, storage, consumer, services, end-to-end, conformance, image, scans) was run on the final commit and every job passed (lint, typecheck, unit, web, migrations, secrets, dependencies, database, schema, services, compatibility, image, image scan, conformance, end-to-end). New tests: 36 unit tests in `backend/tests/test_operations.py` and 26 database tests in `backend/tests/database/test_operations_cli.py`, among them the rollback of each account action with its failing event, the dry-runs, retries of stalled and aborting jobs and the refusal without a terminal; `backend/tests/test_commands_contract.py` runs both new required commands.

The tests were written with the code, so there was no red-test gate; the arbiter judged them afterwards and found one missing requirement (rule 16, the event rolled back with the action), which is now covered. Two reviewers (correctness, design) reported about thirty findings; the real ones were fixed (a retry that crashed or misreported, a cancel that hid an outage, a missing operation identifier, a duplicated deletion sequence, crashes on invalid settings, the missing contract rows, untested dry-runs), and the rest are the decisions and open points above.
