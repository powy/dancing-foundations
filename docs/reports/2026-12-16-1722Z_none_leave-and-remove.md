# feat(organizations): let a member leave and remove a member

- **Task ID:** 2026-12-16-1722Z_none_leave-and-remove
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 57 of 66 on build/services-and-roles, base feat/invitations
- **Feature flag:** none

## Context
A member can leave an organization, and an owner or an admin can remove a member within the role rules (C11, ADR-0044, ADR-0045, ADR-0069). `POST /api/orgs/{organization_id}/leave` leaves and `DELETE /api/orgs/{organization_id}/members/{account_id}` removes; removing oneself is leaving. Both answer `204`. They lock the organization's row first, then the caller's membership, then the target's, and ask `can()` with the role the caller holds at that moment: an owner removes anyone, an admin removes members and admins but never an owner, a member removes no one but may leave. The last owner can neither leave nor be removed (`409 conflict`, nothing deleted), even when other members remain, and two owners leaving at once leave exactly one. Nobody leaves or is removed from a personal organization (`409`). Access ends at the next request, with the session the member had, since the membership is read again each time. A migration grants the application role the right to delete from `memberships` and from no other table. The behavior cases `CONF-ORG-011` and `CASE-ORG-025` to `CASE-ORG-029`, the conformance cases of the routes, the API document, the schema snapshot and the generated client come with it.

## Decisions made during the work
- To confirm: leaving is its own route (`POST …/leave`), and `DELETE …/members/{account_id}` on one's own account identifier is the same operation, under the right to leave. Alternative: one route only, with the account identifier of the caller. Recorded in the agent-log.
- To confirm: the last owner is refused even when they are the only member, and nobody leaves a personal organization (`409 conflict` for both). The rule "the last member leaving deletes the organization, after confirmation" (C11) belongs to the deletion of an organization, the next item, so the refusal is the cautious choice. Alternative: delete the organization when its last member leaves. Recorded in the agent-log.
- To confirm: the refusal of a sole owner is written into the public case `CONF-ORG-011` with a note that the deletion of an organization changes that answer later (ADR-0082): alternative, leave the sole-owner case out of the contract until then.
- To confirm: the refusal of the last owner is the generic `409 conflict`, as for a role change, with no code of its own; a dedicated code can be added with the members page.
- To confirm: a removal that targets an account with no place in the organization is `404 not_found`, like a caller who is no member; an admin who tries to remove an owner is `403`, decided before the last-owner rule.
- To confirm: the audit event of a departure or a removal, the list of members and the members page are left to later items (the audit log is its own item; the list waits for the cursor pagination helper). Pending invitations of a person who leaves stay as they are: they stop holding when they are read or accepted, as the invitation rules already say (C11).
- The migration `7b5e3d9f2a64` only grants `DELETE` on `memberships` (ADR-0075: one operation per revision); the retention registry's lifecycle text for `memberships` now says a membership is deleted when the member leaves or is removed.
- Correction (2026-12-18): CI's `CONF-ORG-011` cases failed: the generated client validates each request and never sent the identifier that is not one, and the request with no session lacked the proof headers, so the server answered `403` before looking for a session → the `422` case goes by plain `fetch` (`plainFetch`, with the session and proof headers), as `conformance/auth/sign-in.test.ts` does, and the request with no session carries `proofHeaders()`, as `CONF-ORG-002`'s does. CI's compatibility job ran main's tests of the application role's rights, which this branch changes on purpose (`DELETE` on `memberships`, ADR-0081): `test:main-on-new-schema` deselects the two that check it, like the tests already in its list.

## Findings
- The test that held the organization's lock in a transaction and sent a departure fails with the lock call disabled (checked), which is what shows the second step of ADR-0069 is taken; two simultaneous requests alone would not, the window being narrow.
- Several existing tests listed the routes of the API document or the rights of the application role by hand; they changed with the new routes and the new right.

## Open points
- Deleting an organization, and the deletion of an account (which must take the same lock first, ADR-0069), are the next items; `lock_organization` and `remove_member` are the pieces to reuse.
- A member cannot yet be found without knowing the account identifier: the list of members comes with the pagination helper.

## How to check
- `mise run lint`, `mise run typecheck`, `mise run test:unit`, `mise run test` (the last needs `mise run services:test`).
- The tests are the last ones of `backend/tests/database/test_organizations.py` (`CASE-ORG-025` to `CASE-ORG-029`) and `conformance/organizations/leaving.test.ts` (`CONF-ORG-011`).
- To verify on GitHub: the `conformance` job runs `leaving.test.ts` against the image; it could not run here (it needs the image build).

## Verification
- `mise run lint`, `mise run typecheck` and `mise run test:unit` (182 passed): green.
- `mise run test`: 880 backend and 182 package tests passed, then the behavior-case coverage check ran.
- `mise run test:web` was not run: the frontend is unchanged but for the generated client, which `mise run typecheck` checks.
- Conformance test: written, linted and typechecked, not run.
- Red-test gate: the tests were written with the code; the arbiter was not asked.
- Review: one correctness reviewer read the change, one round, nothing blocking. Fixed: the rename route took the caller's membership lock before the organization's row, the opposite of removal and leaving, so a rename and a removal of the same admin could deadlock; it now locks the organization first (`lock_organization_and_role`). Fixed: the contract case says a sole owner is refused too until the organization's deletion is built, the success answer's `no-store` header is checked (`CASE-ORG-025`), the simultaneous departures run three times, and two test names no longer claim more than they check. Left as is: one backend test repeats the `404`, `401` and `422` answers of `CONF-ORG-011` with real members, which the conformance case cannot set up.
