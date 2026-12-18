# feat(backend): add the file storage interface, its local implementation and the files table

- **Task ID:** 2026-12-17-0800Z_none_storage-interface
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 67 of 77 on build/services-and-roles, base feat/seed-command
- **Feature flag:** none

## Context
Files go through one interface (ADR-0055). `FileStorage` is a protocol in `core/storage/` with the rules every implementation follows: an atomic `write` that returns the real size and SHA-256, a missing key raises `FileNotFoundInStorage`, deleting an absent object is not an error, a copy is a snapshot, and listing matches whole path segments only. `validate_key` is the one definition of a valid key. `LocalFileStorage` writes through a temporary file that is flushed and renamed over the key, so a reader sees the old object or the new one and never a mix; its signed URLs are HMAC-signed and checked by `verify_signed_url`. One contract suite runs on the local implementation and on eleven deliberately faulty ones, each of which it must reject. The `files` table (ADR-0059) holds the row of a stored object in the states `pending`, `ready` and `deleting`. The database checks that the key is made from the identifiers and that an attachment has no account, and a trigger keeps a published file's key, owner, size, type and name fixed, with the hash written once, so what a ready row says never changes. The service makes each move with one atomic update and returns an outcome when it does not apply. The table is in the retention registry. Not built here: the S3 implementation, the settings that choose an implementation, the transfer routes, the cleanup and deletion tasks and the reconciliation.

## Decisions made during the work
- To confirm: the local implementation uses the standard library (temporary file, `fsync`, rename, run in threads), not obstore. The record names obstore for the S3 implementation, which adds it; disk needed no new dependency. Alternative: obstore's `LocalStore` now. Logged as a decision.
- To confirm: the contract has `write` replace an existing key atomically instead of refusing it. S3 has no conditional write in the portable core (ADR-0056), so "a ready file's key is never written twice" is enforced by the `files` table (a trigger and column grants) and will be by the upload service, as ADR-0058 describes. Logged as a decision.
- To confirm: a key has non-empty segments that never start with a dot, no backslash or control character, at most 1024 bytes and 255 bytes per segment; a prefix is empty or ends with `/`. These are stricter than S3 so that every implementation can keep them.
- To confirm: `copy` of a key onto itself raises `ValueError`, and a copy of a missing source raises `FileNotFoundInStorage`.
- To confirm: no settings (`STORAGE_BACKEND`, folder, signing secret) are added yet, since nothing builds a storage until the transfers. Logged as an assumption.
- To confirm: purposes are not listed in the database, only their format and the pairing with `account_id` (`attachment` has none, any other has one), so a project adds `avatar` without a migration.
- To confirm: the trigger lets an account file change organization (ADR-0055, point 4) but never an attachment.
- The tests were put to the `arbiter` agent, which approved with two fixes (a check that a write in progress is invisible to listing and exists, and a trigger test matching its message), both done. Its other notes were not acted on: the byte-level proof that a ready object is never rewritten needs the upload service, and not every check has a faulty implementation.

## Open points
- Deleting a team organization that has any `files` row fails on the foreign key until the deletion work adds a step for files, probably with the work table of keys that ADR-0059 allows.
- A direct `DELETE` of a `ready` row by the application role is possible and would leave an orphan object; the service marks `deleting` first. A database guard could be added with the deletion task.
- `create_pending` does not check that an account file is stored under the account's personal organization; the routes of the transfers do.
- Local storage allows a key that was a folder to be reused only once empty, and leaves empty folders; S3 has no such case. Generated keys have a fixed depth, so it does not arise.
- `mise run db:check` could not run here (the development database is not started); the models and the migration are checked by the migration tests and `check:schema`.

## How to check
From a fresh checkout of the branch: `mise run setup`, then `mise run lint`, `mise run typecheck` and `mise run test`. The new tests are `backend/tests/test_storage_local.py`, `test_storage_contract_faults.py` and `backend/tests/database/test_files.py`. `mise run generate:schema` leaves no difference, and `BASE=feat/seed-command mise run lint:migrations` passes.

## Verification
- `mise run lint` and `mise run typecheck`: pass.
- `mise run test`: all backend tests pass, with the 182 of the authentication package; the new ones are 33 contract cases on the local implementation, 12 fault cases plus the unbroken control, and 11 on the `files` table.
- `mise run test:unit`: 182 passed. `check:schema` and `lint:migrations`: pass.
- Arbiter at the red-test gate: approved after the two fixes above.
- Review: a correctness review found no blocking issue. Fixed from it: a signature with non-ASCII characters no longer raises, `delete` of a folder or a path under a file is a no-op, the reported size no longer depends on a second `stat` after the rename, a blocking call left the event loop, an unreadable folder in a listing raises instead of lowering the count, key length counts bytes, and the trigger lets an account file change organization. The rest is under Open points.
