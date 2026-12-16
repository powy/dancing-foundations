# feat(backend): create the personal organization and the profile at sign-up

- **Task ID:** 2026-12-15-2203Z_none_personal-organization
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 39 of 66 on build/services-and-roles, base feat/sign-in-and-out
- **Feature flag:** sign_up

## Context
Completing a sign-up now gives the account its profile, its personal organization and the owner's membership of it, in the same transaction that creates the account (ADR-0044, ADR-0054, ADR-0072). The application owns three new tables, created by one revision that runs after the authentication package's: `profiles` (one row per account, no display name until the person gives one), `organizations` (a personal one has no stored name, and the database holds its flag, its account and its name together and allows one per account) and `memberships` (a role of `owner`, `admin` or `member`, an account at most once per organization, an index by account). The writes are the application's transactional extension of the sign-up, called from the completion route through the new `platform/organizations` module's `api.py`. A failure at any write or at the commit leaves no account, no organization, no membership and no profile. The application role may read and insert in the new tables and nothing more. The retention registry, the schema snapshot, the stored formats, the behavior case `CASE-AUTH-009` and the backend's notes follow. The import-contract test's made-up platform module is renamed, since it shared its name with the real one.

## Decisions made during the work
- To confirm: the `memberships` table is created here, with the owner's row, though roles and rights belong to a later change. A personal organization needs an owner the database can see, and ADR-0044 fixes the table's shape (`account_id`, `organization_id`, `role`). Alternative: an owner column on `organizations`, later replaced by a membership. Nothing reads roles yet: no `can()`, no `OrganizationContext`.
- To confirm: `organizations.personal_account_id` (unique, set only while the organization is personal) is added beside the `is_personal` flag of ADR-0054, so the database itself refuses a second personal organization for an account and keeps the flag and the account together. Alternative: the flag alone, with the count checked in code. When a personal organization becomes shareable, both are cleared.
- To confirm: a personal organization stores no name (ADR-0054); a team organization must have a non-empty one, held by a check constraint. A first version of that check let a missing name through (`NULL <> ''` is unknown, so the check passes); its test caught it and it is fixed.
- To confirm: the profile row is created at sign-up with an empty display name, not left to the first edit, so every account has one and later edits are updates. No avatar column exists until file storage does (rule 8).
- To confirm: the application role gets `SELECT, INSERT` only on the three tables (ADR-0081). `OrganizationContext`'s shared lock on the membership row (ADR-0054) will need `UPDATE` on at least one column of `memberships`; the work that builds it grants it.
- To confirm: the retention entries for the three tables are `Permanent` with a lifecycle that defers the deletion steps to the account-deletion and organization work (ADR-0079, C08, C11).
- To confirm: the sign-up behavior is written as one new case, `CASE-AUTH-009`, not black-box (it reads the tables), rather than as a change to `CASE-AUTH-002`. No route and no response changed, so no conformance case is added.
- To confirm: `startup` test `test_a_database_with_only_the_application_series_behind_refuses_to_start` no longer names the application's head revision: it deletes every `alembic_version` row but the package's. The head literal in the other tests moves with each migration, as before.
- Recorded in the agent-log: each of the above.

## Findings
- Accounts that existed before this change (a development database with the flag on) have no profile, organization or membership, and nothing backfills them. No deployed environment has any, since the flag is off by default. If one does, a backfill is a batch task, never a migration (ADR-0075).
- The reviews' remaining minor points are not applied: the `accounts` key stub is declared in two model modules (with `extend_existing`); the constraint and privilege tests live in the sign-up test file.

## How to check
- `mise run services:test`, then `mise run lint`, `mise run typecheck`, `mise run test:unit`, `mise run test`, `mise run check:schema`, `mise run e2e`.
- `mise run migrate` then `mise run db:check`: no difference. `mise run lint:migrations` accepts the revision.
- The tests are in `backend/tests/database/test_sign_up.py` (the ones tagged `CASE-AUTH-009`, and the constraint and rights tests).
- `mise run test:main-on-new-schema` was not run here, since it needs a throwaway checkout of `main`. To verify on GitHub: the `compatibility` job passes with this revision.

## Verification
- Lint, typecheck and unit tests: green. `mise run test`: 550 backend and 111 package tests passed. `check:schema` and `db:check`: clean. Squawk: 0 issues.
- `mise run e2e`: 3 passed, 761 deselected; Playwright 7 passed, 3 skipped (the sign-in cookie spec that was already skipped).
- Red-test gate: the tests were written with the code, in the same commit series; the arbiter was not asked. The one failing test of the work (the `NULL` check above) found a real fault and was fixed.
- Review: three reviewers (correctness, design, risk). Blocking findings, all accepted and fixed: the missing `CASE-` line and requirement tags; a startup test that named the head revision. Minor findings fixed: the index by account, the contract's wording on rights, an always-true assertion, a too-broad `pytest.raises`, unused constants and return value. The arbiter was not needed: no finding was rejected.
