# feat(backend): record the organizations' actions in an append-only audit log

- **Task ID:** 2026-12-16-1841Z_none_audit-log
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 59 of 66 on build/services-and-roles, base feat/organization-deletion
- **Feature flag:** none

## Context
The business audit log of ADR-0077 and ADR-0081 is built. The table `audit_events` is owned by the owner role: the application role holds `SELECT` and `INSERT` only, the database stamps `recorded_at` with a trigger, no foreign key points to or from it, and the function `purge_audit_events` (security definer, fixed search path, 12 months and at most 10 000 lines per call inside it) is the only way to delete a line. A registry in `platform/audit/` declares each action code with the details it allows (`extra=forbid`), whether customers see it and a label key, and `record_event` adds the line to the caller's transaction without committing, so a rolled-back action takes its event with it. The routes of the organizations record `organization.created`, `renamed` and `deleted`, and `membership.invited`, `invitation_accepted`, `role_changed`, `removed` and `left`, only when something was written. Events hold identifiers and roles, never an address, a name or a token. The retention registry, the schema snapshot, `contract/stored-formats.md` and both `AGENTS.md` files follow. The Activity page that reads the log is the next item.

## Decisions made during the work
- To confirm: events are recorded in the routes, inside their unit of work, not in the service functions. Why: the route knows the actor and the clock, and whether anything was written (a role change to the role already held writes nothing). Alternative: pass the actor into each service function, which would also cover future callers such as the account deletion; `backend/AGENTS.md` says a new caller records its own event. Logged as a decision.
- To confirm: only the default codes of ADR-0077 are declared. Resending and revoking an invitation, and the personal organization created at sign-up, record nothing. Alternative: add `membership.invitation_revoked` and an `organization.created` for the personal one. Logged as an assumption.
- To confirm: membership events target the account (`target_type` `account`), invitation events target the invitation, and the details hold roles only (`role`, and `previous_role` for a role change). Alternative: target the membership row, which a removal deletes. Logged as a decision.
- To confirm: the registry holds a label key `audit.action.<code>` with no catalog entry yet. Why: only the Activity page shows labels. Alternative: add the English and French messages now. Logged as a decision.
- To confirm: the 12-month purge function exists and is tested, but no scheduled task calls it, as for `auth_events`; both are listed as not built in `AGENTS.md`. Alternative: schedule both purges here.
- To confirm: the audit module has its own `Actor` with the types `account`, `operator` and `system`, though only `account` is written so far, as the table's check constraint allows all three.

## Open points
- The scheduled purge of both logs, the Activity page, the codes of the exports, the account deletion and the operations, and the recording of the account-deletion and last-member-leaves flows come with the work that builds them.
- `db:check` could not run here (the development database is not migrated in this VM); the migration test that compares models and migrations on a clone passes.

## How to check
- `mise run services:test`, then `mise run test`: the audit tests are `backend/tests/test_audit_registry.py`, `backend/tests/database/test_audit_table.py` and `backend/tests/database/test_audit_events.py`.
- `mise run lint`, `mise run typecheck`, `mise run test:unit`, `mise run check:schema`.

## Verification
- `mise run test`: 926 backend tests and 182 of the authentication package pass, among them the privilege test with the real roles (select and insert only, including column rights; update, delete, truncate, drop and trigger changes refused), the exact purge boundary, the batch caps, and the rollback of each of the eight actions when its event cannot be written.
- `mise run lint`, `mise run typecheck`, `mise run test:unit` (182) and `mise run check:schema` pass; `contract/schema.sql` is regenerated. The upgrade, downgrade and upgrade test passes with the new revision.
- Red-test gate: the tests were written with the code, as the item has no spec; no arbiter verdict was asked.
- Review: one round of the correctness, design and risk reviewers, with no spec (the ADRs). One blocking finding, that only two of the eight actions had a rollback test, was fixed with a test per action and the acceptance. Minor findings fixed: column rights in the privilege test, a `Literal` actor type, a test that the role names match `Role`, stale wording. Minor findings left as open points: the scheduled purge, recording in services, the personal organization's event, the label catalogs.
