# feat: the members page, the invitation page, and leaving and deleting from the general page

- **Task ID:** 2026-12-22-0650Z_none_organization-members-pages
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · base: Stack: 3 of 4 on feat/organization-members-api, base feat/organization-idempotency-and-limits
- **Feature flag:** none

## Context
The frontend now has the pages C11 asks for. `/o/{id}/settings/members` lists the members and the pending invitations, each with its cursor, and shows only what the API says the caller may do: the role select offers `can_change_role_to`, removal needs `can_remove`, the invitation form needs a non-empty `can_invite_roles` and offers those roles, and sending again or revoking needs `can_manage`. `/invite#token=…` reads the token from the fragment, removes it from the address bar, shows what the link offers and accepts it with the signed-in account. The general page of a team organization links to the members page and ends with leaving (a first try without confirmation; the form of the name and the password appears only when the API asks for them, as for the last member) and, for an owner, deleting with a recent proof and the name typed. Messages are in English with a French draft; the end-to-end suite invites, accepts, changes a role and removes a member through the pages.

## Decisions made during the work
- An invitation, a resend and the creation of an organization carry an `Idempotency-Key` (added at review, decision D08.1 of the parent's review): the invitation form's and the creation form's key is renewed when a field changes (and after an invitation was sent), as on the new item page; a row's resend key is renewed once a resend succeeded, so a retry after a failure replays and a deliberate second resend sends again. A `409 idempotency_key_in_progress` is told as the generic failure. The creation page also tells `409 organization_limit_reached` in its own sentence.
- To confirm: a signed-out visitor on the invitation page is offered sign in only, with the instruction to open the link again afterwards; the fragment is removed from the address bar at once, as on the other token pages, so the link is not kept across the sign-in. Sign-up stays behind the `sign_up` flag. Alternative: keep the token in session storage and offer sign-up.
- To confirm: leaving and deleting prove identity by password only (`authReauthenticate`), as the profile page does; an account with no password cannot pass them until re-authentication by an email code exists.
- To confirm: the delete action is shown to the role `owner` (the general page has no `can_*` fields); the API stays the judge.
- To confirm: changing a role or removing a member acts at once, with no confirmation step; a role change to owner is one selection.
- To confirm: the invite form defaults to the lowest role offered, never to the first (owner).
- To confirm: a member with no name and no address (only managers see addresses) is shown as "A member", reusing the activity page's message.
- To confirm: the invitations list is requested only when the caller may invite.
- Small duplications between pages (the role names, the fragment read, the re-authentication call) were left, since a feature never imports another and the three copies in this feature are short.

## What was tried
The first invitation form defaulted to the first role the API lists, which is owner; the correctness review caught it and it now defaults to the lowest.

## Open points
- No end-to-end case for leaving as the last member, deleting, sending again or revoking; the unit tests cover them against mocks.

## How to check
- `mise run test:web` (the cases are in `frontend/src/features/organizations/members-pages.test.tsx`), `mise run lint`, `mise run typecheck`.
- `mise run e2e`: `e2e/tests/organization-members.spec.ts`.
- Or all of CI's jobs: `bash /home/agent/director/dancing-foundations/ci-check.sh`.

## Verification
- Arbiter on the tests: changes needed (reloads not awaited, accepted token and the order of proof and leave not checked, the 422-first leave untested); all fixed, plus the cases of the default role and the `409`.
- Review: the correctness reviewer found the owner role preselected and every `409` told as a personal organization (both fixed), the invitations list asked of plain members and its failure hidden (fixed), stale organization data after leaving, deleting or demoting oneself (fixed: the queries are removed or invalidated), and `429` on a resend (fixed). The design reviewer found no blocking point; the small duplications are listed above.
- Web tests: 33 in the organization pages' three files pass; end-to-end: 3 passed, including the new case. `ci-check.sh`: every job passed (lint, typecheck, web tests 140, backend, schema, services, image and its scan, conformance, end-to-end) except the unit job, which listed the end-to-end spec files and now lists the new one; the unit job then passed (182).
