# feat(backend): add the items entity, scoped to its organization

- **Task ID:** 2026-12-16-1955Z_none_items-entity
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 61 of 66 on build/services-and-roles, base feat/activity-page
- **Feature flag:** none

## Context
The example entity of C03 is built as the first part of the reference every new entity copies. The `items` table (organization and author references, a title of 1 to 200 characters, an optional description, a version, timestamps set in UTC) comes with its migration, its checks and indexes, and the application role's rights to read, insert and delete. The routes `POST` and `GET /api/orgs/{organization_id}/items` and `GET` and `DELETE /api/orgs/{organization_id}/items/{item_id}` go through the organization context, ask `can()` again in their own unit of work, answer `404` for a non-member and for an item of another organization, list newest first with the cursor of `core/pagination.py`, and write instants with six fractional digits in UTC whatever the session's time zone. Writes lock the organization and the caller's membership (ADR-0054, ADR-0069). Deleting an organization now deletes its items first, through cleanups the application hands over, since a platform module cannot import a feature (proposed ADR-0213). The contract document, the schema snapshot, the generated client and the behavior cases (`CONF-ITEMS-001` to `007`, `CASE-ITEMS-001` to `011`) come with it. Not built here: sorting, the edit with `ETag` and `If-Match`, `Idempotency-Key`, attachments, the pages and the seed.

## Decisions made during the work
- To confirm: owners and admins delete items; every role views and creates them (`item.view`, `item.create`, `item.delete` in `can()`).
  Why: C03 leaves the rights open, members use the organization without managing it (C11) and a deletion is the cautious side. Alternatives: members delete their own items, every role deletes. Logged in the agent-log.
- To confirm: ADR-0213 (proposed): `delete_organization` takes a required list of per-feature cleanups, set at assembly in `main.py`, and runs them before its own tables in the same transaction.
  Why: the platform level cannot import a feature, ADR-0044 forbids database cascades, and the items' foreign key would block the deletion. Alternatives: a workflow, a cascade, an import-time registry (all in the record). Known limit written in it: a huge organization deletes its rows in one request while holding the organization's lock.
- To confirm: this item ships create, read, list and delete; the list is paginated by cursor now but has no sort option, and there is no edit, `ETag` or audit event.
  Why: the edit with `If-Match` and the sorting are the next items, and items are not among ADR-0077's sensitive actions. Alternatives: a `PATCH` now, an audit event for creation and deletion.
- To confirm: `description` is limited to 5000 characters, a title or description may not hold a NUL character (`422`), and `created_by` refers to accounts only, not by a composite key to memberships.
  Why: C03 gives no limit; PostgreSQL text refuses NUL; a member who leaves must not block or erase the items they made. Alternatives: no limit, a composite key.
- To confirm: `created_at` and `updated_at` are written from the application's clock, as for organizations, although C03 says the database sets them (the columns keep their database default).
  Why: one clock for the instant of the action and the audit event, and a value the test can control. Alternative: leave them to the database and read them back.
- To confirm: the items routes have no release flag.
  Why: every route needs a session, and an account exists only through sign-up, which is behind `sign_up`, as for the organizations' routes. Alternative: a flag `items`, off by default.
- To confirm: the reads (`GET`) take the plain membership check, as the activity page does, and only create and delete lock the organization and the membership.
- To confirm: `ix_items_created_by` is created now, as the index of a foreign key, although the account deletion that would use it is not built.

## Findings
- Five conformance cases of the organizations (`CONF-ORG-002`, `005`, `009`, `011` twice) fail on the branch this one stacks on, before any change here: the generated client's request validator refuses an invalid body before it is sent, so the case sees no response. The items' cases that send invalid input use plain `fetch` for that reason. The five are left as they were.
- The first version re-checked the membership in the writing routes with no lock; the review showed an item written while its organization was being deleted would fail on the foreign key with a `500`, and that adding only the membership lock would deadlock with the deletion. `lock_role_for_write` takes the organization `FOR KEY SHARE` first.

## Open points
- ADR-0213 is proposed and the code relies on it.
- The listing's sort options, its query-count bound and its stability under inserts come with the next item; the edit with `ETag`, `If-Match` and merge patch, the `Idempotency-Key` on creation, the pages and the seed also remain.
- Each new feature that owns a table of an organization adds its cleanup in `main.py` in its own change.
- The three routes that read share the unlocked check and the cursor 422 block with the activity route; a shared helper is worth extracting with the third paginated list.

## How to check
From a fresh checkout of the branch: `mise run setup`, then `mise run lint`, `mise run typecheck`, `mise run test` (it starts the test services; `CASE-ITEMS-001` to `011` in `backend/tests/database/test_items.py`) and `mise run conformance` (needs Docker; `CONF-ITEMS-001` to `007` in `conformance/items/items.test.ts`). `mise run generate:contract`, `mise run generate:schema` and `mise run generate:client` leave no difference.

## Verification
- `mise run lint`, `mise run typecheck`: pass.
- `mise run test`: 972 passed in the backend, 182 in the authentication package; the coverage check of the `CASE-` cases passes.
- `mise run conformance`: the items' cases pass; the five failures above are the only ones, and are the same on the parent commit.
- Review: three reviewers (correctness, design, risk). One blocking finding, raised by two of them (no lock on the membership in the writing routes), accepted by the arbiter and fixed with a concurrency test of a removed member and of a deleted organization. Fixed minor findings: the cleanups argument is required and typed, NUL characters, the page-boundary tie test, the rollback of the cleanup, the time zone really in force, the exact rights of the role. Left as minor: the shared lookup and cursor helpers, the unreachable `403` documented on create, list and get, the `_PRIVATE` name of the no-store header.
