# feat(items): limit and page an item's attachments and clean up files never attached

- **Task ID:** 2026-12-22-2140Z_none_attachment-limits
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 2 of 2 on feat/storage-settings, base feat/storage-settings
- **Feature flag:** none

## Context
An item now carries at most `APP_ITEM_ATTACHMENTS_MAX` files, 20 by default and from 1 to 50. Attaching one more is refused with `409` and the new public code `attachment_limit_reached`. The list of an item's attachments takes `cursor` and `limit` and answers `next_cursor` beside the unchanged `attachments` field (ADR-0060), so the previous frontend keeps working. The periodic cleanup task also marks `deleting` a `ready` file of a use that has a link (`item_attachment`) that nothing linked within 24 hours (`UNATTACHED_FILE_DELAY`), as ADR-0059 does for abandoned uploads; the deletion task then removes its object. An upload policy declares its link table and column, so the files module imports no feature, and a use without a link is never cleaned up for this reason. The contract gains `CONF-FILES-012` and `CONF-FILES-013`, `CASE-FILES-014` and `CASE-FILES-015`, the setting, the problem code and the regenerated API document and client.

## Decisions made during the work
- To confirm: the limit's code is a new public code `attachment_limit_reached` with status `409` and no parameters, not `conflict` and not `422`. A caller must tell a full item from an already attached file; the alternatives were `conflict` (ambiguous) and a `422` field error.
- To confirm: the default limit is 20 and the setting is capped at the default page size (50), so the item page, which reads only the first page, never hides an attachment. Following the cursor in the frontend would lift the cap.
- To confirm: the cleanup of files never attached runs inside the existing hourly cleanup task rather than a new task, so no new schedule is registered; the task keeps its name `platform.files.cleanup_stale_uploads`, which now covers both jobs.
- To confirm: the delay is 24 hours from the file's last write, which for an unlinked file is the moment it became `ready`. Attaching writes the file's row after inserting the link, so a cleanup that read the file earlier re-reads it and leaves it alone, and a cleanup that moved the file first makes the attachment refuse it. No migration was needed. The alternative, a `linked_at` column, would need a backfill, which migrations must not do.
- To confirm: attaching locks the item's row exclusively (it was shared) so two attachments count one after the other; it also tells "already attached" before "limit reached", so a retry of a completed attach is still a conflict.
- To confirm: `UploadPolicy.link` is a typed `UploadLink(table, column)` naming a feature's table by string, tested against the model metadata, instead of a registry the feature fills at import, which a worker that did not import the feature would leave empty.
- The first review found the cleanup could win against an attachment already committed (a plain row lock creates no new row version); the second and third points above are its fix. No decision record was needed.

## Findings
Under READ COMMITTED a locking subquery re-checks a row only when the row has a new version, so locking a file without writing it protects nothing against a statement whose snapshot is older. Writing the file's row after the link also removes a lock cycle with a detachment of the same file.

## Open points
- The item page reads the first page of attachments only; the cap of the setting keeps that correct, but a project that wants more than 50 attachments needs the page to follow `next_cursor`.
- The third interleaving of the race (the cleanup's snapshot taken before the attachment commits, its lock taken after) cannot be forced in a test; the two others are tested.

## How to check
- `mise run services:test`, then `mise run test` (backend, 1170 tests), `mise run lint`, `mise run typecheck`.
- `mise run conformance` runs `CONF-FILES-012` and `CONF-FILES-013` with `APP_ITEM_ATTACHMENTS_MAX=3`.
- `bash` the repository's full check, then `mise run e2e`.

## Verification
- Backend tests: 1170 passed; lint and typecheck clean.
- With the limit comparison and the cleanup's "no link" condition deliberately broken, the two matching database tests failed; restored.
- Review: the correctness reviewer found one blocking race (fixed as above), two untested races (the two testable orders are now tested) and minor points; the design reviewer's simplifications were applied except the reuse of some test helpers and merging the two batch loops. The arbiter confirmed the fix and asked for the two race tests, the object in the cleanup test, the precedence of the conflict and the link between the cap and the page size, all done.
- Frontend tests: 120 passed, after the list mocks gained `next_cursor`.
- Full check (every job of CI but the clean start, end-to-end suite included): `ci-check: every job passed`.
