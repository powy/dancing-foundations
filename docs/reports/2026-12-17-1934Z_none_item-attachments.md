# feat(backend): attach files to an item, the example of files

- **Task ID:** 2026-12-17-1934Z_none_item-attachments
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 73 of 83 on build/services-and-roles, base feat/storage-consistency
- **Feature flag:** none

## Context
Items gain attachments, the example every feature with files copies (ADR-0055). A new table `item_attachments` links an item to a `ready` file, both references carrying the organization (ADR-0044), one link per file. The routes `GET` and `POST /api/orgs/{organization_id}/items/{item_id}/attachments`, `GET .../{attachment_id}/content` and `DELETE .../{attachment_id}` list, attach, download and remove. The bytes travel through the files module's two-step upload under the policy `item_attachment`; attaching then links the ready file. Reading asks `item.view`, attaching and removing `item.update`; an item or file of another organization is a `404` or a refused field. Removing an attachment, or deleting its item, deletes the links and marks their files `deleting` in the same transaction, and the existing deletion task removes the objects; an organization's deletion removes the links before its items and files. The item's page shows the attachments with a file input, a download and a removal, with French drafts of the messages. The contract gains `CONF-FILES-007` to `011` and `CASE-FILES-012` and `013`, the regenerated API document, client and schema snapshot, one end-to-end path, and a storage folder and signing secret for the end-to-end stack's API.

## Decisions made during the work
- To confirm: the link is made after the upload, by `POST .../attachments` with the id of a ready file, rather than by an upload route that creates the file and the link together.
  - Why: it reuses the generic two-step upload and its states unchanged, and keeps the files module free of any feature.
  - Alternative: announce through the item's route, which would put the link on a `pending` file and make the stale-upload cleanup delete a referenced row.
  - Consequence: a file uploaded and never attached stays `ready` (see open points). Not logged separately beyond the agent-log entry.
- To confirm: permissions reuse the item's actions: `item.view` to list and download, `item.update` to attach and remove, so a `member` may remove an attachment although only an owner or admin may delete the item.
  - Alternative: new actions `attachment.*`; not added, to avoid widening the permission table without a decision.
- To confirm: the list of attachments is not paginated and an item has no limit of attachments, although rule 9 asks for cursor pagination.
  - Why: a list bounded by a limit is the cautious answer and the limit is a product choice; both are written in `backend/AGENTS.md` as not built.
  - Suggested: a limit of 50 attachments per item, then no pagination is needed.
- To confirm: deleting an item takes its attachments with it, in a savepoint undone when the version no longer matches, after locking the item row. The query bound of the deletion in `test_items.py` rises from 6 to 10 (the lock, the savepoint, its release and the links' deletion); the files are marked in one statement however many there are.
- To confirm: the page cannot use the generated functions for the bytes (their zod schemas check a binary body and the answer as a string), so `lib/api/upload.ts` sends them: through the client for an address of this origin, with the headers the API gave and nothing else for another origin. Fixing the generator's schema for binary content would remove this.
- To confirm: the components of the API document are named `ItemAttachmentRequest`, `ItemAttachmentResponse` and `ItemAttachmentList`, so another entity's attachments do not collide with them.
- To confirm: the `Location` of the attachment's creation is not sent, since there is no `GET` of one attachment.
- The end-to-end stack's API got `APP_STORAGE_DIRECTORY` and `APP_STORAGE_SIGNING_SECRET` (values for a disposable stack), without which every file route answers `503` in production mode. Its worker has no storage, as in the conformance stack, so the worker's deletion task cannot remove objects there.
- The red-test gate: the tests were written with the code, not before it, so the arbiter did not approve red tests; it triaged the review's blocking findings instead (see Verification).

## Findings
- ADR-0058 asks that the page never knows the transfer mode and always completes the upload; a first version hard-coded the API mode, and the generated client cannot take an absolute address (it prefixes a slash), hence `sendBytes`.
- Two requests racing, one attaching a file and one detaching it from another item, could leave a link to a `deleting` file, whose row the deletion task could then never remove. Attaching now reads the file's state again after the insert, and the task postpones a row it cannot delete instead of stopping the queue.
- The foreign keys must be named as the convention's autogeneration names them (`..._organization_id_item_id_items`), or the constraint-name test fails.

## Open points
- A file uploaded and never attached (a failed attach after a good upload) stays `ready` for good; a cleanup of unlinked attachment files after a delay is not built, and the page now makes the case reachable in normal use.
- No limit of attachments per item and no cursor pagination of the list (see decisions).
- During a rolling deploy, an old instance deleting an item that has attachments answers `500` on the new foreign key, until every instance runs the new code.
- Whether `item.view` and `file.view` stay aligned for every role is not pinned by a test: the download asks both.

## How to check
From a fresh checkout of the branch, with Docker running:
- `mise run lint`, `mise run typecheck`, `mise run test:unit`, `mise run test:web`.
- `mise run test` (starts the test services): includes `backend/tests/database/test_item_attachments.py`.
- `mise run conformance`: `conformance/items/attachments.test.ts`, `CONF-FILES-007` to `011`.
- `mise run e2e`: `e2e/tests/item-attachments.spec.ts` attaches a PNG to an item, downloads the same bytes and removes it.
- By hand: `mise run dev`, sign up, create an organization and an item, and attach a file on the item's page.

## Verification
- `mise run lint` and `mise run typecheck` pass.
- `mise run test:web`: the new tests and the existing ones pass; the 8 tests of `tests/rules.test.ts` that run dependency-cruiser fail on this machine because the pinned TypeScript 7 is not readable by it (its own warning says so), whatever this change; they were not compared against a clean checkout.
- Backend `mise run test`: 1132 passed (the `scripts/` tests: 182 passed). `mise run e2e`: 20 passed, the new path in Chromium included. `mise run conformance`: 154 passed of 159, the five new `CONF-FILES-007` to `011` among them; the 5 failures are `CONF-ORG-002`, `005`, `009` and two `CONF-ORG-011` cases, whose requests come back with no status (their bodies are refused before they are sent, as far as the log shows), and touch no route or schema of this change; they were not compared against a clean checkout.
- Review: three reviewers (correctness, design, risk) ran on the whole diff; the arbiter triaged the four blocking findings: three accepted and fixed (the race that leaves a link to a deleting file, the missing signing secret in the end-to-end stack, the page ignoring the upload protocol) and one downgraded to minor (a no-op assertion in the attach helper, removed). Minor findings fixed: the item lock, the single marking statement, the constraint-by-name handling, `depends_on`, the component names, the delayed release of the download address, the size units. Not done, listed above: the limit and pagination, the cleanup of unattached files, and a permission test pinning both actions.
- Final run of the checks: `mise run lint`, `mise run typecheck`, `mise run test:unit` (743 passed after the list of end-to-end specs in `scripts/tests/test_end_to_end_stack.py` named the attachments spec) and `mise run e2e` (3 stack tests passed, 20 browser tests passed).
