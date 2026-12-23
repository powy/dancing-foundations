# feat(accounts): export the data of an account as a ZIP archive

- **Task ID:** 2026-12-21-2330Z_none_data-export
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 1 of 3 on feat/data-export, base main
- **Feature flag:** none

## Context
A person can export their data from the profile page (C08, ADR-0052, ADR-0055, ADR-0077, ADR-0079). `POST /api/account/export` writes, in one transaction, a `pending` account file with the purpose `export` in the personal organization, the audit event `export.requested` and the task `platform.accounts.generate_data_export`, and answers `202`. The worker builds a ZIP on local disk, one file at a time, holding `data.json` (profile, settings, terms acceptances, memberships, and the items and attached files of the organizations the account is the only member of; the files go under `files/<identifier>-<name>`), stores it under the file's key and makes the file `ready` with `export.completed`. `GET /api/account/export` says where it stands, and `GET /api/account/export/download` sends the archive after a recent proof of identity. Every route finds the file through the session's account only, so another account or an owner of an organization the person belongs to finds nothing. The task checks again that the account still has access before it writes and before it publishes; an export over `APP_EXPORT_MAX_SIZE_BYTES` or of an account that lost access is given up with `export.failed` and a reason. An export is refused 7 days after it became ready, whatever the purge does, and the periodic task `platform.files.expire_exports` marks the expired ones `deleting`. The profile page gets the button, the polling and the download behind the password; the Activity page words the three events. The end-to-end stack gives the API and the worker one shared storage volume.

## Decisions made during the work
- To confirm: the export is a `files` row (purpose `export`, filed in the personal organization), with no new table and no migration; `pending` is generating, `ready` is downloadable, `deleting` is replaced, expired or given up. Alternative: a `data_exports` table with a failed state. Logged as a decision.
- To confirm: a given-up export leaves no row, so the page tells a failure only when an archive it asked for disappears, and the reason is in `export.failed` (`too_large`, `access_revoked`, `interrupted`, `error`). Alternative: a failed state, which needs a migration. Logged as an assumption.
- To confirm: one export at a time per account, a request replaces a ready export, and a `pending` file with no job waiting for over an hour is taken for lost and given up as `interrupted` by the next request.
- To confirm: the page asks for the password again before the download, as the deletion does, since the browser downloads by navigation and a `403` would show raw JSON.
- To confirm: the default size limit is 1 GiB (`APP_EXPORT_MAX_SIZE_BYTES`); the declared sizes of the files are checked before the build, the archive's size after each file.
- To confirm: `data.json` is built in memory (small text rows); only the archive and the files stream. An abort cancels the task at its next await. Only an aborted last attempt gives the export up as `interrupted`: the queue retries an aborted job like a failed one while attempts remain (Procrastinate's worker asks the task's retry strategy for any `CancelledError`; ADR-0211), so an earlier attempt leaves the file `pending` for the retry. The first version gave the export up on every abort, which turned each worker restart during an export into a failure; the review corrected it.
- To confirm: the files of an organization are those attached to items, the only organization files that exist.
- To confirm: the audit events carry the personal organization, so the person's Activity page shows them (customer visible, as ADR-0077 lists).
- To confirm: the e2e and conformance stack gets a `storage` volume, initialized once as root, shared by the API and the worker; a deployment with separate API and worker containers on local disk needs the same.
- The red-test gate: the tests were written with the code, not before it, so the arbiter did not approve red tests; it triaged the review findings.

## Findings
- On the end-to-end stack the worker had no storage settings and no disk shared with the API, so an export could not finish; found by the review.
- The organization file routes looked a file up by organization and identifier only, so an export was reachable there with no recent proof and no expiry; they now ignore any file that is not an attachment.

## Open points
- What `APP_EXPORT_MAX_SIZE_BYTES` measures is not settled: the pre-check sums the stored file sizes, the later checks measure the compressed archive.
- The page cannot say why an export failed, and a download that the API refuses shows the browser's raw answer.
- A legitimate run longer than an hour can be given up by a new request.
- The expiry date is computed in three places that agree; a shared function would prevent drift. `formatInstant` now exists in three frontend features.
- The data export of a shared organization, which its owners make, is not built.

## How to check
- `mise run services:test`, then `mise run test` (`backend/tests/database/test_data_export.py` holds `CASE-AUTH-033` to `CASE-AUTH-037`), `mise run lint`, `mise run typecheck`, `mise run test:web`.
- `mise run conformance` runs `conformance/account/export.test.ts` (`CONF-AUTH-030` to `CONF-AUTH-032`) and `mise run e2e` runs `e2e/tests/data-export.spec.ts`.

## Verification
- The full check (`ci-check.sh`: lint, typecheck, unit, web build and tests, migrations, secrets, dependencies, database tests, schema, services, compatibility, image, image scan, conformance, end-to-end) ends with `every job passed`, on the final commit. `mise run conformance` runs the three new `CONF-AUTH-030` to `CONF-AUTH-032` cases against the image, and `mise run e2e` the new export spec.
- `backend/tests/database/test_data_export.py`: 18 tests pass; each new check was driven by the case it proves (access revoked, expiry, size limit, isolation between accounts, a missing object, a lost run).
- Review: a correctness and a design reviewer ran one round and the arbiter triaged their findings. The blocking one (the worker without the API's storage) and the others it called to fix now are fixed, each with a test where it asked for one; the rest are in the open points. No blocking finding is open.
