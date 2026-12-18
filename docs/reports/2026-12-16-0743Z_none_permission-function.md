# feat(backend): add the permission function can()

- **Task ID:** 2026-12-16-0743Z_none_permission-function
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 52 of 66 on build/services-and-roles, base feat/memberships-and-roles
- **Feature flag:** none

## Context
Every decision about what a member may do in an organization now lives in one pure function, can(), in platform/organizations (ADR-0045), exported through the level's api.py with the Role and Action enums. It takes the role the caller holds in the organization and an action, and for actions that involve another member (invite, remove, change a role) the target's role and, for a change, the new role. The rights follow the default content (C11): owners do everything, admins rename the organization and manage members, admins and invitations but never an owner, members view, list and leave, and nobody grants a role above their own. Deleting an organization is for owners. A missing or unknown role or action is refused, so a new action stays closed until a rule opens it. State rules such as keeping the last owner are not rights and stay with the operations that come later.

## Decisions made during the work
- To confirm: can() takes the member's role rather than an account and a resource, as ADR-0045's sketch writes it.
  - Why: the organization context (next item) finds the membership, so the function stays pure and testable as a table; the account would add nothing to the rules.
  - Alternatives: can(account, action, resource) reading memberships itself (I/O in the rules).
  - If wrong: the signature changes in one place, before any route uses it.
- To confirm: the action list (view, rename, delete, invitation management, member list, leave, remove, change role) is the one the default content implies; later items add actions with their rules.
- To confirm: an admin may invite, remove and re-role other admins, as "an admin manages members, admins and invitations, but not owners" reads; an admin cannot grant owner.

## How to check
- `uv run --project backend pytest backend/tests/test_permissions.py`
- `mise run lint`, `mise run typecheck`, `mise run test:unit`

## Verification
- test_permissions.py: 38 passed (a table per role for plain actions, the member-management matrix, role changes, refusals of missing and unknown input).
- `mise run lint` and `mise run typecheck`: pass. `mise run test:unit`: 182 passed.
- Red-test gate: tests were written with the function in one step, no arbiter run; the table is the specification of the rights above.
- Review skill: not run; the change is one pure module and its table.
