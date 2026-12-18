# feat(backend): add the two-step file upload and the download

- **Task ID:** 2026-12-17-1700Z_none_file-transfers
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 69 of 78 on build/services-and-roles, base feat/object-storage
- **Feature flag:** none

## Context
Files can now be uploaded and downloaded (ADR-0058). A member announces a file with `POST /api/orgs/{organization_id}/files`, naming a use (an upload policy), a name, a size and a type; the answer says where to send the bytes. By default the bytes go through the API (`PUT .../content`), which counts them as they stream and cuts the stream as soon as it passes the use's size limit. A use declared in `direct` mode answers a signed address instead, and the same `POST .../complete` publishes the file in both modes, so a client never needs to know which mode applies. The type is detected from the first bytes against a closed list the policy allows, never taken from what the client says. Download goes through the API with the permission checked on every request, always as an attachment with `nosniff`. Reusing an upload address after completion changes nothing served: the row is claimed by one atomic update, and a direct upload is copied to a final key that no signed address points to. The local disk is chosen by `APP_STORAGE_DIRECTORY`; without it the file routes answer 503. The contract, the generated client, the schema snapshot, the settings and the behavior cases (`CONF-FILES-*` in the conformance suite, `CASE-FILES-*` in the backend tests) are updated with the routes. Deleting a team organization now removes the rows of its files.

## Decisions made during the work
- To confirm: the policy is named by the client and fixed on the server (`item_attachment`: 25 MiB, a closed list of documents and images, API mode); a use in `direct` mode is declared in `platform/files/policies.py` and no route or frontend change is needed. The foundation declares no direct use, so the direct mode is tested with policies given to the test application.
- To confirm: only the first bytes are used to detect the type (PDF, PNG, JPEG, GIF, WebP and plain text), so a use can only allow what `content_type.py` recognizes.
- To confirm: the signed address of the local storage (`PUT /api/storage/{key}`) is exempt from the session and CSRF guard, its signature being the proof; it accepts only `PUT`. Alternative: have the client send the CSRF header, which breaks the protocol on S3.
- To confirm: the file routes carry no release flag (rule 20); they answer 503 until a storage directory is set, which is off by default in every environment except development. Alternative: a flag with a 404 dependency.
- To confirm: only the local disk is chosen by settings; the S3 settings stay with the storage-consistency item.
- To confirm: deleting an organization deletes the rows of its files but not their objects (no storage call inside a transaction); the reconciliation of the next item is the one that finds an object with no row.
- To confirm: a zero-byte file is refused with 415, since no type can be detected from no bytes.
- To confirm: the tests that followed the new routes (route lists, the migration head, the code list of "awaiting the first route", now empty) were changed to match, since `payload_too_large` is now declared by a route.
- Correction (2026-12-18): Squawk refused the check constraint on `files`, added and validated at once. It stays so, as an exception of ADR-0075 written in the revision: the table is new, created two revisions earlier, and holds no row wherever the scan could block writes, since the file routes answer `503` until a storage directory is set. The rest of ADR-0075's recipe (`NOT VALID`, then `VALIDATE` in a revision of its own) was judged not worth it for an empty table.

## Findings
- The test client of the backend sends the CSRF proof on every request, which hid that a signed direct upload failed the CSRF guard for a client following the protocol; the test of the signed address now uses a client with neither a session nor a proof.
- The foreign key from `files` to `organizations` has no cascade, so any file blocked the deletion of its organization until the cleanup was added.

## Open points
- A signed address stays valid for its lifetime after completion, so a late write leaves an orphan staging object that nothing cleans yet (it changes nothing served); the cleanup and the reconciliation of the storage-consistency item must cover everything under `staging/`.
- A claimed row whose upload then fails for a reason other than size or type (a disconnect, a storage error) stays `pending` and refuses retries with 409 until the cleanup of stale uploads exists.
- Announcing a file has no quota or rate limit, and a presigned S3 `PUT` carries no content-length condition: both belong with the S3 settings and the cleanup.
- The uploader is not recorded on an attachment row: any member with `file.upload` who knows a pending file's identifier can send its bytes.
- The content hash of a direct upload is left empty; no task fills it yet.
- The migration adds its check constraint to `files` in the same revision as its columns, which is safe only while `files` has not shipped; the Squawk run of `mise run lint:migrations` was not made here.
- The conformance case sending 26 MiB may show as a reset connection instead of a 413 through the proxy; `mise run conformance` was not run here (it needs the production image).
- The two-concurrent-requests case (`CASE-FILES-003`) tests the atomic claim in sequence, not a true race.

## How to check
From a fresh checkout of the branch with Docker running: `mise run setup`, then `mise run lint`, `mise run typecheck`, `mise run test:unit`, `mise run test` and `mise run check:schema`. Then `mise run conformance` for the `CONF-FILES-*` cases against the production image.

## Verification
- `mise run lint` and `mise run typecheck`: clean. `mise run test:unit`: 182 passed. `mise run check:schema`: fresh. `mise run test`: 1111 backend tests passed and 182 of the authentication package.
- `mise run conformance` and `mise run lint:migrations` were not run.
- Red-test gate: the tests were written with the code in an earlier session and not submitted to the arbiter separately; the review below covers them.
- Review (one round, correctness and risk reviewers): blocking, fixed: the signed upload address failed the CSRF guard for a client following the protocol; deleting an organization with files failed on the foreign key. Fixed too: the signed route verifies the literal `PUT`, and an upload claims the file before abandoning it for its size. The other findings are listed under Open points, or not acted on: a release flag (see the decisions), the duplicated counting helper, the log assertion of `CASE-FILES-007`, the trailing-byte decoding of text detection.
