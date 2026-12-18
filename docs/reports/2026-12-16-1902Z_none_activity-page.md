# feat(backend): show an organization's activity to its owners

- **Task ID:** 2026-12-16-1902Z_none_activity-page
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 60 of 66 on build/services-and-roles, base feat/audit-log
- **Feature flag:** none

## Context
The Activity page of ADR-0077 (point 8) is built. `GET /api/orgs/{organization_id}/activity` goes through the organization context and lists the organization's audit events, newest first, in pages with an opaque cursor. Only owners may read it: the new action `audit.read` of `can()` is given to owners. Only events whose code is marked visible to customers are returned, with only the details their code declares, and no request or trace identifier. The cursor pagination helper of ADR-0060 (`core/pagination.py`) is added: base64url JSON read strictly, bound by a hash to the endpoint and the organization, 50 items by default and 100 at most. The frontend page `/o/{organization_id}/settings/activity` shows the events with their date, a sentence per action code and a button for older activity, and the general page links to it for owners. The behavior cases `CONF-ORG-013` and `CASE-ORG-035` to `CASE-ORG-037`, the conformance tests, the translations (English and a French draft) and both `AGENTS.md` files follow, and the status of CTR-S10 in the contract spec is updated.

## Decisions made during the work
- To confirm: the route lives in `platform/organizations/activity_routes.py`, not in `platform/audit/`. Why: the organizations record into the audit log, so `audit` cannot import the organization context without a cycle (the import contract refuses it). Alternative: invert the dependency by passing the context into an audit router. Logged as a decision.
- To confirm: the response names the actor and the target by identifier and type only, and the page shows "You", "A member", "The support team" or "The system". Why: showing a member's name needs the profile, and `accounts` imports `organizations`, which imports `audit`, so a profile cannot be read from here without a cycle; the list of members is not built either. Alternative: a lookup function in `accounts/api.py` called from the organizations package, adding a display name to the response once the members list exists. Logged as an assumption.
- To confirm: the page translates the action code with its own messages (`activity_*`), and the registry's `audit.action.<code>` label keys stay unused. Why: a message needs the actor and the roles as parameters, which a label key alone does not carry. Alternative: catalog entries for the label keys and the sentence built from them.
- To confirm: a non-owner gets `403` `forbidden` (as for the other organization routes whose permission a member lacks), not `404`. Alternative: `404` to hide the page's existence; the member already knows the organization exists.
- To confirm: the cursor is refused with the existing field code `invalid` on `query.cursor`, with no new problem or field code. Why: ADR-0060 asks for the same `422` as an invalid parameter. Alternative: a dedicated `invalid_cursor` field code.
- To confirm: the page is reached at `/o/{organization_id}/settings/activity` (default content) and linked from the general page for owners only. The route file is `settings_.activity.tsx`, so it is not nested under the settings page.
- To confirm: the time shown is formatted with `Intl.DateTimeFormat` in the application's language and the browser's time zone, not the account's `time_zone` setting.
- To confirm: CTR-S10 is marked "in review" in the contract spec: the generic non-member tests (`conformance/organizations/context.test.ts`) and the organization cases are now all written.

## Open points
- Names instead of "A member", with the members list; the label catalogs of the registry.
- The conformance suite (`mise run conformance`) was not run here: it needs Docker and builds the production image. The backend tests of the same route pass.
- The frontend rule tests of `tests/rules.test.ts` (8) fail on the base branch of this stack as well, in this VM.

## How to check
- `mise run services:test`, then `mise run test` (the new tests are `backend/tests/test_pagination.py` and `backend/tests/database/test_activity.py`).
- `mise run test:web` (`activity-page.test.tsx`), `mise run lint`, `mise run typecheck`.
- `mise run conformance` runs `conformance/organizations/activity.test.ts` against the image.
- `mise run generate:contract` and `mise run generate:client` leave no difference.

## Verification
- `mise run test`: 954 backend tests and 182 of the authentication package pass, among them the new `test_pagination.py` and `database/test_activity.py` (owners only, scoping, visible codes and declared details, retention, paging without gap or repeat, default and maximum page size, refused cursors).
- `mise run lint` and `mise run typecheck` pass; `contract/openapi.json` and the generated client are regenerated. `mise run test:web`: the 5 new and existing organization page tests pass; the 8 tests of `tests/rules.test.ts` fail identically without this change.
- Red-test gate: the tests were written with the code, as the item has no spec; no arbiter verdict was asked.
- Review: one round of the risk and correctness reviewers. Fixed: the French sentences were built from fragments, so each action has a sentence for "you" and one for another actor; events past the 12 months of retention are not shown even before the purge runs; an operator's identifier is never returned; stored detail values are validated, not only their keys; the cursor is read after the permission check; the context hash is length-prefixed; the page size test now proves the default and the maximum. Minor findings left: the test imports helpers from `test_audit_events.py`; a failed "older activity" load replaces the list with an error; the settings link tests the role by name; a departed account still shows as "A member".
