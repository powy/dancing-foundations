# feat(organizations): create an organization and its general page

- **Task ID:** 2026-12-16-0852Z_none_organization-creation
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 54 of 66 on build/services-and-roles, base feat/organization-context
- **Feature flag:** none

## Context
Any signed-in account can now create a team organization and become its owner, and read and rename it on its general page (C11). `POST /api/orgs` writes the organization and the creator's membership as `owner` in one transaction. `GET` and `PATCH /api/orgs/{organization_id}` go through the organization context (ADR-0054): a rename needs `can()`, the version read in `If-Match` (`428` without it, `412` when stale, ADR-0067) and a team organization (`409` for the personal one, which has no name). The organization gains a `version` and `updated_at`, and the application role may update only the name, those two columns and a membership's role. The frontend adds `/o/new`, which opens the general page of the organization it made, and `/o/{organization_id}/settings`, which shows the role and renames, sending the version it displayed; both are translated in English and French. The behavior cases `CONF-ORG-002` to `CONF-ORG-004` and `CASE-ORG-007` to `CASE-ORG-010` and their conformance and end-to-end tests are added, and the API document, the client and the schema snapshot are regenerated.

## Decisions made during the work
- To confirm: the rename asks for the caller's role again in its own unit of work with a shared lock on the membership (`lock_role`), which ADR-0054 asks for at every unit of work and the context's report deferred to this first writing route. It is done in the routes, not in `unit_of_work`. PostgreSQL needs an `UPDATE` right for a row lock, so the application role gets `UPDATE (role)` on `memberships`, which the next item needs anyway. Alternatives: no lock; a generic check in `unit_of_work`. Recorded in the agent-log.
- To confirm: renaming the personal organization is `409 conflict`, and a member's rename is `403 forbidden`. Alternative: a `422` on the name. Recorded in the agent-log.
- To confirm: `version` is a `bigint` (Squawk refuses an added `integer`); the API still shows a number.
- To confirm: a name is trimmed, 1 to 100 characters; the limit is mine, no record gives one. A `PATCH` that names nothing is `200` with no write and no new version; `name: null` is `422`.
- To confirm: the pages show the rename form to every role and tell a `403`, since the API does not say what a role may do. Alternative: hide the form by role name in the frontend.
- To confirm: the shared pieces of the account pages (`AccountPageFrame`, `TextField`, `HomeLink`, `useAccount`) move to `frontend/src/components/`, since a feature never imports another (ADR-0003). Recorded in the agent-log.
- To confirm: after creating, the page opens the general page, since the main page `/o/{organization_id}/` is not built. The role is `owner` in the creation answer, not read back.
- To confirm: not built, left to later items: an audit event for a creation or a rename (the audit log is its own item), a limit of organizations per account, `Idempotency-Key` on the creation (ADR-0068; its table is not built), rate limiting, and `Cache-Control: private, no-store` (the answers carry `no-store`).
- Correction (2026-12-18): CI's `CONF-ORG-002` got no status for the invalid names, because the generated client refuses a request the contract refuses before sending it → the invalid bodies of that case are now sent with plain `fetch` (as `conformance/auth/sign-in.test.ts` does); the client stays for the valid requests.

## Findings
- In this VM dependency-cruiser sees no module (it rejects the installed TypeScript 7.0 as unsupported), so the frontend boundary check cruises 0 files and 8 tests of `frontend/tests/rules.test.ts` fail. This comes from the environment, not from this change; I did not run them on the branch before it. The feature-boundary rule was applied by hand (see the move above).
- The generated client refuses an empty name before sending it, so the creation page handles an empty name itself.

## Open points
- The page does not hide the rename form from a member.
- The generic second membership check in `unit_of_work` is still to build, before another route writes.

## How to check
- `mise run lint`, `mise run typecheck`, `mise run test:unit`, `mise run test`, `mise run test:web`.
- `BASE=feat/organization-context mise run lint:migrations`.
- The tests are `backend/tests/database/test_organizations.py`, `conformance/organizations/creation.test.ts`, `frontend/src/features/organizations/organization-pages.test.tsx` and `e2e/tests/organization.spec.ts`.
- To verify on GitHub: the `conformance` job runs `creation.test.ts` against the image, and the end-to-end job runs `organization.spec.ts`; neither could run here (they need the image build).

## Verification
- `mise run lint`, `mise run typecheck`: green. Migration lint: ok. `mise run test`: 812 backend and 182 package tests passed, the behavior-case coverage check ran after them. `mise run test:unit`: passed after updating the end-to-end file list test.
- `mise run test:web`: 92 passed, 8 failed, all in `tests/rules.test.ts` (see Findings).
- Conformance and end-to-end tests: after the correction, `mise run conformance` and `mise run e2e` ran in `ci-check.sh` and passed (the `CONF-ORG-002` case included).
- Last line of `ci-check.sh` (fresh checkout, 2026-12-18): `ci-check: FAILED: migrations compatibility`. `web-test`, `conformance` (the `CONF-ORG-002` case included) and `e2e` pass. Neither failure comes from this branch: `migrations` is Squawk refusing an `INTEGER` in the rate-limit counters migration of `packages/auth`, which an earlier branch of the stack adds; `compatibility` is two tests of `main` that list the auth tables and do not know `rate_limit_counters` and `oidc_exchanges`, added by that same earlier part of the stack.
- Red-test gate: the tests were written with the code; the arbiter was not asked. No separate review round was run.
