# chore: remove the release flag of sign-up

- **Task ID:** 2026-12-22-1600Z_none_remove-sign-up-flag
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · base: main
- **Feature flag:** none

## Context

The release flag `sign_up` hid the sign-up routes until the pages and the personal organization existed. Both are built, so the flag has done its job. The flag list is empty again, the accounts router no longer depends on the flag, and `FLAG_SIGN_UP` is gone from the development task, the end-to-end mail stack and the conformance settings. Tests that enabled the flag no longer do, and the test that sign-up answers 404 with the flag off is removed with the flag. The comments and documents that explained the routes' lack of a flag are removed or reworded.

## Decisions made during the work

- To confirm: the test that sign-up answers 404 while the flag is off was deleted, not rewritten, because rule 20 asks for it only while a flag exists. The flag machinery stays covered by `test_flags.py`, which uses its own sample flags.
- To confirm: the `api` override in `infra/e2e/mail.yml` was removed, since its only content was the flag. The stack test now asserts that `mail.yml` leaves the API alone, so it keeps its production settings.

## How to check

- `mise run lint`, `mise run typecheck`, `mise run test:unit`.
- `grep -rn "FLAG_SIGN_UP\|SIGN_UP, require_flag" .` finds nothing outside decision records and past reports.
- `mise run test` (after `mise run services:test`), `mise run test:web`, `mise run conformance` and `mise run e2e` for the slow suites.

## Verification

- The arbiter approved the changes to the tests.
- Full CI check (lint, typecheck, unit, web build and tests, migrations, secrets, dependencies, database, schema, services, compatibility, conformance, end-to-end): every job passed, on the change and again on the commit that holds the cleanups and this report.
- Review: the correctness and design reviewers ran on the change; stale comments and documents they and the arbiter listed were fixed in a second commit.
