# test(backend): prove the database refuses a reference to another organization

- **Task ID:** 2026-12-16-0619Z_none_memberships-and-roles
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 51 of 66 on build/services-and-roles, base test/consumer-project
- **Feature flag:** none

## Context
The `memberships` table, its three roles and the owner's membership of the personal organization already exist, built with the personal organization (ADR-0044). What ADR-0044 still asks of them is an integration test with two organizations showing that the database rejects a cross-organization reference. This change adds it: a table made inside the test references memberships by the composite foreign key `(organization_id, membership_id)` to `(organization_id, id)`; a row of the same organization is accepted, and a row pointing at an existing membership of another organization is refused by the constraint. The same file checks that an account has one membership per organization and that only the roles `owner`, `admin` and `member` are accepted. The backend's notes name the test.

## Decisions made during the work
- To confirm: the reference is proven with a table created inside the test, since no business table exists yet.
  Why: adding a real table only for a test would put unused schema in the migrations; the `items` entity will carry the same proof on its own table. Alternative: a permanent table in a migration. Revert: delete the test's `CREATE TABLE`.
- To confirm: no schema change. The existing constraints (`UNIQUE (organization_id, id)`, per-organization uniqueness of accounts, the role check) already satisfy ADR-0044; the test only fixes them.

## How to check
- `mise run services:test`, then `cd backend && uv run --locked pytest -m 'database or not database' tests/database/test_organization_integrity.py`
- `mise run lint`, `mise run typecheck`, `mise run test:unit`, `mise run test`, `mise run e2e`.

## Verification
- New test file: 7 tests pass. Backend suite with four workers: 738 passed. One earlier run with `--numprocesses auto` showed errors in unrelated database tests that pass alone and in the rerun; they were not reproduced.
- `mise run lint`, `typecheck` and `test:unit` (182 passed) pass. `mise run e2e`: 16 end-to-end tests passed, 3 conformance tests passed.
- No red-test gate approval was needed: the change adds tests only, over constraints that already exist. The review loop was not run: the change is test-only.
