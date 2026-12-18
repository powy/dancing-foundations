# feat(frontend): add the pages that list, show, create, edit and delete items

- **Task ID:** 2026-12-16-2203Z_none_items-pages
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 65 of 66 on build/services-and-roles, base feat/idempotency-keys
- **Feature flag:** none

## Context
The frontend gets the pages of the items (C03). `/o/{organization_id}/items` lists them in the order chosen among the API's three sorts, with a button that loads the next page on the cursor. `/o/{organization_id}/items/new` creates one. `/o/{organization_id}/items/{item_id}` shows an item in the same form, saves it with the version it displayed in `If-Match`, offers to reload when the API answers `412`, and deletes it after a confirmation, again with `If-Match`. The creation sends an `Idempotency-Key` per submission (ADR-0068). Every text is a Paraglide message with its French draft, and the organization's general page links to the list. An end-to-end test creates an item through the form, edits it from two tabs and sees the stale edit refused.

## Decisions made during the work
- To confirm: the `Idempotency-Key` of the creation form is renewed whenever a field changes, and kept when the same submission is sent again, since the API refuses a key sent with another body (`422`).
- To confirm: an emptied description is sent as `null` in the merge patch, and the title and the description are both always sent, rather than only the fields that changed.
- To confirm: the deletion asks for a second click ("Yes, delete it") in the page rather than a browser dialog, and a `404` on delete counts as deleted.
- To confirm: the forms are shown to every role and a `403` is told, as on the organization's general page, since the API does not yet say what a role may do.
- To confirm: a `403` while reading an item shows the same text as a `404`, so the page says nothing more than the API does about what exists.
- To confirm: the list is a plain list of titles linking to the detail page; no search or filter, since the API has none.

## How to check
From a fresh checkout of the branch: `mise run setup`, then `mise run lint`, `mise run typecheck` and `mise run test:web` (`frontend/src/features/items/item-pages.test.tsx`). `mise run e2e` runs `e2e/tests/items-pages.spec.ts`. By hand: `mise run dev`, sign up, create an organization, and follow "See the items of this organization".

## Verification
- `mise run lint` and `mise run typecheck`: pass.
- `mise run test:web`: the 9 new tests pass. Eight tests of `tests/rules.test.ts` (dependency-cruiser cases) fail, and they fail the same way on the parent branch without this change (105 pass, 8 fail of 113).
- `mise run test:unit`: pass.
- `mise run e2e`: 19 passed, including `items-pages.spec.ts`.
- No red-test gate: the tests were written with the pages, not before.
