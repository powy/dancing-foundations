# feat(organizations): allow several owners and keep the last one

- **Task ID:** 2026-12-16-0912Z_none_organization-roles
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 55 of 66 on build/services-and-roles, base feat/organization-creation
- **Feature flag:** none

## Context
An organization can now have several owners, and it always keeps one (C11, ADR-0044, ADR-0069). `PATCH /api/orgs/{organization_id}/members/{account_id}` changes a member's role. It asks `can()` with the role the caller holds at that moment, so an owner changes any role, an admin changes members and admins but never an owner or to owner, and a member changes none (`403`). Under the organization's lock, the last owner's role cannot change to another, by their own hand or another's (`409 conflict`, nothing written). An owner who is not the last can promote another owner, then step down. The change locks the organization's row first, then the caller's membership, as ADR-0069 orders, and checks again under the lock, so two changes that would each leave the organization without an owner leave exactly one. No migration was needed: the application role already holds the column right on `memberships.role`. The behavior cases `CONF-ORG-005` and `CASE-ORG-011` to `CASE-ORG-013`, the conformance cases of the route, the API document and the generated client come with it.

## Decisions made during the work
- To confirm: a member is addressed by the account's identifier in the path (`/members/{account_id}`), since a client knows its own account identifier and a membership is unique per organization and account. The answer is `account_id` and `role`. Alternative: the membership's identifier, which no route gives yet. Recorded in the agent-log.
- To confirm: the refusal of the last owner's change is the generic `409 conflict`, with no code of its own. Alternative: a dedicated public code (`last_owner_required`) for the interface to tell it from other conflicts; it is additive and can be added with the members page.
- To confirm: the route takes no `If-Match`: a role is a value set by an authority, not text edited from a version read, and the lock decides every race. Asking for the role already held is `200` with no write.
- To confirm: the list of members, the frontend page and the audit event of a role change are left to later items (the list needs the cursor pagination helper, the members page comes with invitations, the audit log is its own item). Without the list, only a caller who knows the account identifier can use the route.
- Correction (2026-12-18): CI's `CONF-ORG-005` case for a role that does not exist and an unknown field failed, because the generated client validates each request and never sent the invalid ones → the case now sends those three bodies with plain `fetch` (`plainFetch`, with the session and proof headers), as `conformance/auth/sign-in.test.ts` does; the valid cases keep the generated client.
- To confirm: an unknown target account and a member of another organization are both `404 not_found` for a caller who is a member, and a role change of the personal organization's only owner is `409` like any last owner.

## Findings
- Two threads that each build an application in one process break the SQLAlchemy tracing on shutdown (`No listeners found for event`), so the simultaneous-request test shares one application and two sessions.
- A test with two simultaneous requests does not fail when the lock is removed, since the window is narrow. The deterministic test holds the organization's lock in a transaction, sends the change and shows it waits and then sees the state the other change left; it fails without the lock (checked by disabling the call).

## Open points
- A member cannot yet be found without knowing the account identifier: the list of members is next, with the members page.
- Leaving, removal and account deletion must take the same lock first (ADR-0069); `lock_organization` and `change_member_role` are the pieces to reuse.

## How to check
- `mise run lint`, `mise run typecheck`, `mise run test:unit`, `mise run test`.
- The tests are the last ones of `backend/tests/database/test_organizations.py` (`CASE-ORG-011` to `CASE-ORG-013`) and `conformance/organizations/roles.test.ts` (`CONF-ORG-005`).
- To verify on GitHub: the `conformance` job runs `roles.test.ts` against the image; it could not run here (it needs the image build).

## Verification
- `mise run lint` and `mise run typecheck`: green.
- `mise run test`: 829 backend and 182 package tests passed, then the behavior-case coverage check ran. `mise run test:unit`: passed.
- `mise run test:web` was not run: the frontend is unchanged but for the generated client, which `mise run typecheck` checks.
- The new tests run alone: the role cases, the two simultaneous cases (three attempts each) and the lock-wait case pass; the lock-wait case fails with the lock call disabled.
- Conformance test: the four `CONF-ORG-005` cases pass in the conformance job run by `ci-check.sh` (after the correction).
- Last line of `bash ci-check.sh` (2026-12-18): `ci-check: FAILED: migrations compatibility conformance`. None comes from this change: `migrations` is Squawk on the rate-limit counters migration of the auth package, `compatibility` is two auth-table tests of main's code against the stack's migrations, and `conformance` is one test, `CONF-ORG-002` in `organizations/creation.test.ts` (the branch below, same cause as the remark: the client never sends the invalid names), 117 of 118 passed. Left as they are, since the remark names only `roles.test.ts`.
- Red-test gate: the tests were written with the code; the arbiter was not asked. No separate review round was run.
