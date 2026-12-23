# feat: choose the object storage by settings and add the health report

- **Task ID:** 2026-12-22-1950Z_none_storage-settings
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 1 of 2 on feat/storage-settings, base main
- **Feature flag:** none

## Context
The S3 implementation of `FileStorage` could only be built by tests. Five settings now choose it at run time: `APP_STORAGE_S3_BUCKET`, `APP_STORAGE_S3_ENDPOINT`, `APP_STORAGE_S3_REGION`, `APP_STORAGE_S3_ACCESS_KEY_ID` and `APP_STORAGE_S3_SECRET_ACCESS_KEY`. Setting the bucket chooses S3 for the API and the worker alike, through `create_storage`. A wrong choice stops the process at start, naming the setting: a bucket without both keys, an S3 setting without a bucket, a bucket together with `APP_STORAGE_DIRECTORY`, an empty secret, an endpoint that is not a plain origin, and an `http` endpoint in production. The new command `python -m app.health_report [--json]` shows the number of stored objects no row names, by running the same count as the reconciliation (ADR-0059, ADR-0074), beside the database check; each check is independent, so one that cannot start is its own failed line. Direct uploads through S3 use its signed addresses; the local disk's signed upload route answers `404` when the storage is S3, since its signing secret has a published value outside production. The contract's settings list and `AGENTS.md` are updated.

## Decisions made during the work
- To confirm: the health report is a command, `python -m app.health_report`, kept out of `contract/commands.md` (whose required set is pinned by a test), since ADR-0074 names the report but no HTTP route or command exists for it. Alternative: an authenticated route; rejected for lack of an operator role.
- To confirm: the report runs the reconciliation's count live instead of reading a stored result of the periodic task. A stored result needs a table, a migration and a retention entry; the live count is simpler. Its limit: on a very large bucket with many orphans it can pass the 120 s limit of the check and then shows "could not be read" with no number.
- To confirm: no file storage configured is reported as healthy (the file routes answer 503 by design), not as a failure.
- To confirm: a bucket together with `APP_STORAGE_DIRECTORY` is refused. `mise.toml` sets the folder for every `mise` command, so a developer who wants S3 must run the process outside `mise`: an empty `APP_STORAGE_DIRECTORY` is not read as unset but as the current folder (`.`), and is refused beside the bucket too.
- To confirm: the endpoint is checked as a plain origin and `http` is refused in production, as the OIDC issuer is; ADR-0057 does not ask for it.

## Findings
`mise.toml` sets `APP_STORAGE_DIRECTORY` for every command, so tests of the settings must clear it. The reconciliation does one `exists` request per candidate orphan, which is what makes the live count slow on a large bucket.

## Open points
The stored result of the periodic reconciliation and the operations command that deletes orphan objects are not built. The shared parts of `storage_check` and `health_report` (rendering, argument parsing) are duplicated; a third command would justify a shared helper.

## How to check
From a fresh checkout: `mise run services:test`, `mise run lint`, `mise run typecheck`, `mise run test:unit`, `mise run test`; then `mise run test:storage` (the S3 test of the settings runs against the emulator). To see the report: `cd backend && uv run python -m app.health_report`.

## Verification
`lint` and `typecheck` pass. `mise run test`: 1155 passed before the review fixes and 3 settings tests failed for the folder variable of `mise`, which the tests now clear; the settings and health report tests pass after the fixes (32). `mise run test:storage`: 36 passed, including the one that stores and serves a file through the emulator from the settings. Red-test gate: the `arbiter` approved the tests as proportionate, and asked for the folder variable to be cleared in the settings tests and for a test of the failed-check path; both done. Review: `reviewer-correctness` and `reviewer-design` found no blocking problem except the live count's limit on a large bucket (recorded above as a decision to confirm); the fixes applied: empty secret, endpoint origin, lone region, https in production, no assertion in `create_storage`, checks that cannot crash the report, no storage not a failure, a test of the failed-check path.
