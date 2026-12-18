# feat(backend): replay the creation of an item sent again with its idempotency key

- **Task ID:** 2026-12-16-2150Z_none_idempotency-keys
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 64 of 66 on build/services-and-roles, base feat/items-concurrency
- **Feature flag:** none

## Context
The creation of an item takes an optional `Idempotency-Key` header, one UUID per action (ADR-0068). A request sent again with the same key, by the same account, for the same method, route and body, gets the first response (status, body, `Location`, `ETag`, `Cache-Control`) and creates nothing. The key is claimed in the same transaction as the creation, under the primary key of the new `idempotency_keys` table, so identical requests sent at once create one item: the second waits for the first to commit, then replays it. The membership is checked before the claim, so a member removed since cannot replay. A key used with another body or organization is `422` `idempotency_key_reused`, a key still in progress is `409` `idempotency_key_in_progress`, and a value that is not a UUID is `422` on `header.Idempotency-Key`. Only a success is stored, with the three headers above and no credential. A key older than 24 hours counts as absent when read, and a daily periodic task purges the complete ones in batches and never one in progress (ADR-0079). The table is in the retention registry. The contract document, the schema snapshot, the generated client, the problem codes and the behavior cases (`CONF-ITEMS-015` and `016`, `CASE-ITEMS-026` to `037`) come with it. Not built here: the frontend's key per form submission, and the routes that require a key.

## Decisions made during the work
- To confirm: a key is scoped to the account (primary key account and key), so the same key sent by two accounts is two independent requests, where ADR-0068 reads as a `422` for a different account. Why: a `422` would tell one account that another used the value; the rule's aim, never returning another request's response, holds. Alternative: a global key. Logged in the agent-log as a decision; ADR-0068 may need a one-line clarification.
- To confirm: the 24-hour window is a constant (`IDEMPOTENCY_WINDOW` in `core/retention.py`), not a setting, so the floor of ADR-0079 point 6 needs no check yet. Alternative: a setting with a startup floor.
- To confirm: a key must be a UUID in canonical written form (no braces, no `urn:`); anything else is `422`. The ADR says "one UUID per action" only.
- To confirm: two new public problem codes, `idempotency_key_reused` (422) and `idempotency_key_in_progress` (409), rather than the generic `conflict`, so a client can retry on the second.
- To confirm: the stored body is `jsonb`, so a replay has the same members as the first response but possibly in another order.
- To confirm: only the creation of an item takes the key for now, as optional; the `Idempotency-Key` handling is in `platform/idempotency/` for the next creation that needs it.
- The red tests were put to the `arbiter` agent, which asked for the first decision above to be recorded and for a test that the fingerprint depends on the method and the path; both were done, and the misnamed test was renamed.

## How to check
From a fresh checkout of the branch: `mise run setup`, then `mise run lint`, `mise run typecheck`, `mise run test` (`backend/tests/database/test_idempotency.py`) and `mise run conformance` (`CONF-ITEMS-015` and `016`). `mise run generate:contract`, `generate:schema`, `generate:client` and `generate:problem-codes` leave no difference, and `BASE=feat/items-concurrency mise run lint:migrations` passes.

## Verification
- `mise run lint` and `mise run typecheck`: pass.
- `mise run test`: all backend tests and the 182 of the authentication package pass, including the 17 new ones in `test_idempotency.py` and the coverage check of the behavior cases.
- `mise run conformance`: 143 passed, 5 failed: the same five organization cases (`CONF-ORG-002`, `005`, `009`, `011` twice) that fail on the parent branch; `CONF-ITEMS-015` and `016` pass.
- Arbiter at the red-test gate: not approved at first, for the account scoping not being recorded and a test name that overclaimed; both fixed as above.
- Not run: the end-to-end suite, which this change does not touch.
