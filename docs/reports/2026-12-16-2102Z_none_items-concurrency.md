# feat(backend): edit and delete an item under an ETag and If-Match

- **Task ID:** 2026-12-16-2102Z_none_items-concurrency
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 63 of 66 on build/services-and-roles, base feat/items-listing
- **Feature flag:** none

## Context
An item can now be edited. `PATCH /api/orgs/{organization_id}/items/{item_id}` merges only the fields it names (JSON Merge Patch, ADR-0062): an absent field keeps its value, `null` clears the description, a `null` or empty title is `422`, and `version` is not a field. It needs the version the caller read in `If-Match` (ADR-0067): `428` without one, `412` when it is not the current one, `*` and a malformed tag included, and a `W/` prefix is accepted. The check is also in the SQL statement (`UPDATE … WHERE version = …`), so two edits made from one version never both succeed. `DELETE` of an item needs `If-Match` in the same way. Creation, read and edit answer the `ETag`. Not found, forbidden and unauthenticated answers come before the version is asked. The application's database role may update only the four columns an edit writes. The contract document, the schema snapshot, the generated client, the behavior cases (`CONF-ITEMS-009` to `014`, `CASE-ITEMS-018` to `025`) and an end-to-end test through the HTTPS proxy come with it. Not built here: `Idempotency-Key`, the pages and the seed.

## Decisions made during the work
- To confirm: every role may edit an item (`item.update`), as every role may create one; deletion stays with owners and admins.
  Why: an edit can be undone by another edit, a deletion cannot. Alternatives: owners and admins only, or the author only. Logged as a decision.
- To confirm: `DELETE` of an item now requires `If-Match` (`428` without), as ADR-0067 says of `PATCH` and `DELETE` on a human-edited resource. This changes a route built earlier in the stack, and `CONF-ITEMS-006` now sends the version.
  Alternative: leave the deletion unconditional. Logged as a decision.
- To confirm: the application role gets `UPDATE` on `title`, `description`, `version` and `updated_at` only, by a revision of its own; the owner, the author and `created_at` cannot be changed by the application whatever the code does.
  Alternative: table-wide `UPDATE`. Logged as a decision.
- To confirm: the item has no nested document, so "a nested partial update keeps sibling settings" is shown by the account settings (`merge_document`, built earlier), not by items. Alternative: a JSONB column on items, which nothing needs. Logged as an assumption.
- To confirm: a `PATCH` that names no field is accepted and changes nothing, the version included. Alternative: bump the version, or refuse it with `422`.
- To confirm: an edit that finds the item after the version check but loses the race answers `412`; a `DELETE` that loses it to another deletion answers `412` too, not `404`. Alternative: read again to tell them apart, one more query.
- To confirm: the query bounds of the trace test are 6 for the edit and 6 for the deletion (it now reads the item first to answer `404` before `428`).
- To confirm: the end-to-end test goes through Caddy, which does not compress responses, so it shows the tag passes the proxy but not a weakened one; the weak form is covered by `CONF-ITEMS-011` and `CASE-ITEMS-021`. Alternative: add `encode` to the stack's Caddyfile.
- The migration test constants naming the head revision (`test_migrations.py`, `test_startup.py`, `test_worker.py`) move to the new revision.
- Correction (2026-12-18): CI's compatibility job ran the base's test that the application role cannot change the items, which this branch grants on purpose (`UPDATE` of the edited columns, ADR-0081): `test:main-on-new-schema` deselects it, like the tests already in its list.

## Findings
- The generated client validates a request body before sending it, so the refusals of `PATCH` (`CONF-ITEMS-012`) use plain `fetch`, as `CONF-ITEMS-003` does.
- The conformance run fails the same five cases of the organizations as on the parent branch (`CONF-ORG-002`, `005`, `009`, `011` twice); every items case passes.

## Open points
- The frontend does not send `If-Match` yet; the pages that edit and delete items come with `items-pages`.
- The `Idempotency-Key` of ADR-0068 is not built.

## How to check
From a fresh checkout of the branch: `mise run setup`, then `mise run lint`, `mise run typecheck`, `mise run test` (`CASE-ITEMS-018` to `025` in `backend/tests/database/test_items.py`), `mise run conformance` (`CONF-ITEMS-009` to `014`) and `mise run e2e` (`e2e/tests/items-concurrency.spec.ts`). `mise run generate:contract`, `generate:schema` and `generate:client` leave no difference, and `BASE=<parent commit> mise run lint:migrations` passes.

## Verification
- `mise run lint`, `mise run typecheck`: pass.
- `mise run test`: all backend tests pass, 182 in the authentication package; the coverage check of the `CASE-` cases passes.
- `mise run conformance`: 141 passed, 5 failed (the organization cases above, as on the parent branch).
- `mise run e2e`: 3 spec files, 18 runs across three browsers, all pass.
- `mise run check:schema` and `lint:migrations` (against the parent commit): pass.
- Red-test gate: the tests were written with the code in the same branch; no arbiter verdict on them beforehand. No separate review round was run.
