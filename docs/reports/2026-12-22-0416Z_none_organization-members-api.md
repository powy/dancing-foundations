# feat: list an organization's members and pending invitations

- **Task ID:** 2026-12-22-0416Z_none_organization-members-api
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · base: Stack: 1 of 4 on feat/organization-members-api, base main
- **Feature flag:** none

## Context
Two routes list what an organization's pages need: `GET /api/orgs/{organization_id}/members` (any member) and `GET /api/orgs/{organization_id}/invitations` (owners and admins), each with cursor pagination from `core/pagination.py`. Both go through the organization context, so a non-member gets the same 404, and both ask `can()` again in their own transaction with the membership read afresh. The answers also say what the caller's role may do: the roles a member can be given and whether they can be removed, the roles the caller may invite with, and whether each invitation can be managed, so the pages hide what is refused. Sending an invitation again and revoking it now write the audit events `membership.invitation_resent` and `membership.invitation_revoked` in the action's transaction, with the invitation as target and the role as the only detail. The cases are CONF-ORG-014, CONF-ORG-015 and CASE-ORG-038 to CASE-ORG-042 of the behavior cases; the contract document and the generated client are regenerated.

## Decisions made during the work
- To confirm: a member's address is shown only to owners and admins (`null` for a plain member), since a member has no need of the others' addresses. Alternative: show it to every member. Logged in the agent-log; the change is one condition in `member_list_routes._member_item`.
- To confirm: the members list reads the display name from the `profiles` table through a lightweight, unbound `table()` declaration, and the address from the authentication package's `accounts` table. `platform/accounts` already imports `platform/organizations`, so importing its `api.py` here would be a cycle. Alternatives: compose the page in `workflows/` from a batch read exposed by `accounts/api.py`, or record a decision allowing the exception. A reviewer flagged this as a boundary exception; it is reversible and local to one file.
- To confirm: lists of roles (`can_change_role_to`, `can_invite_roles`) run from the highest role down (`owner`, `admin`, `member`), written into CONF-ORG-014 so another backend can match it.
- To confirm: the invitations list shows open invitations including expired ones, flagged `expired`, because an expired open invitation can still be sent again or revoked. Accepted and revoked ones are not listed.
- To confirm: the caller's own row has `can_remove` false; leaving is a separate action.
- The permission to read the invitations list is `can(role, INVITATION_MANAGE, target_role=member)`, true for owners and admins; no new permission action was added.
- The audit codes were added to the registry, `contract/stored-formats.md` and ADR-0077's table; the AGENTS.md paragraph of what is built was updated.

## How to check
- `mise run services:test`, then `mise run test`: the new cases are in `backend/tests/database/test_member_lists.py` and `test_audit_events.py`.
- `mise run lint`, `mise run typecheck`, `mise run conformance` (the cases are in `conformance/organizations/lists.test.ts`).

## Verification
- Backend suite: all pass except one parallel-run flake of `test_migrations` that passes alone; the new and changed tests pass (39 in the two files).
- `mise run lint` and `mise run typecheck` pass; the contract and client are regenerated and checked.
- Arbiter at the test gate: changes needed (a membership changed after the dependency read was not tested; role arrays compared in an order the contract did not state; a conformance behavior tested twice in the backend). All three were fixed, as were the tie-break, the cross-endpoint cursor, the admin target and the 403 refusal gaps.
- Review: the design reviewer found no blocking problem; the correctness reviewer found the `profiles` boundary question above (kept, listed as `To confirm:`), the address right (now computed from the member-removal right, once) and the AGENTS.md wording and the 403 audit test (both fixed).
