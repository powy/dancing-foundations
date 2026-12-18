# feat(organizations): let an owner delete an organization

- **Task ID:** 2026-12-16-1807Z_none_organization-deletion
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 58 of 66 on build/services-and-roles, base feat/leave-and-remove
- **Feature flag:** none

## Context
An owner can delete a team organization with all it holds (C11, ADR-0044, ADR-0045, ADR-0069, ADR-0070). `POST /api/orgs/{organization_id}/delete` takes the organization's name in the body and answers `204`. It needs a recent proof of identity (`403 reauthentication_required`) and the owner's right (`403`), refuses a personal organization (`409`) and a name that is not the stored one (`422` on `name`). Under the organization's row lock, the service deletes the invitations, the memberships and the organization in one transaction, and cascades nothing. A migration grants the application role `DELETE` on `organizations` and `invitations`. The dependency `require_recent_authentication` moves to `core/current_session.py`, and the accounts re-export it, so the organizations need not import the accounts. The contract, the generated client, the schema snapshot, the retention registry, the behavior cases (`CONF-ORG-012`, `CASE-ORG-030` to `CASE-ORG-034`) and both `AGENTS.md` files follow.

## Decisions made during the work
- To confirm: the route is `POST /api/orgs/{organization_id}/delete`, not `DELETE` with a body. Why: some proxies and clients drop a body on `DELETE`, and `…/leave` set the pattern. Alternative: `DELETE /api/orgs/{id}` with a body or header. Logged as a decision.
- To confirm: `require_recent_authentication` moved to `core/current_session.py`. Why: accounts import organizations, so organizations cannot import accounts (ADR-0003). Alternative: duplicate it. Logged as a decision.
- To confirm: the last member leaving still gets `409`; C11's "the last member leaving deletes the organization" is not built, and the owner deletes explicitly. Why: it is the built and tested behavior of the previous item. Alternative: make a sole owner's leave call the deletion. The note of `CONF-ORG-011` and `AGENTS.md` now say it is not built. Logged as an assumption.
- To confirm: no grace period, and the name is compared exactly after trimming (case counts); a mismatch is `422` with the field code `invalid_choice`. Alternative: soft deletion with cancellation, a case-insensitive comparison. Logged as a decision.
- To confirm: the proof is asked before the role, so an admin with a stale proof is asked for the password before being told `403 forbidden` (written in `CASE-ORG-033`). Alternative: check the role first, which needs the proof inside the unit of work.
- To confirm: no audit record and no log line for the deletion, since the audit is built by the next item (`organization.deleted`, ADR-0077).
- Correction (2026-12-18): CI's compatibility job ran main's tests of the application role's rights, which this branch changes on purpose (`DELETE` on `organizations` and `invitations`, ADR-0081): `test:main-on-new-schema` deselects the three that check it, like the tests already in its list (the fourth one that failed, in `test_sign_up.py`, is deselected below it, by leave-and-remove).

## Findings
- `mise run conformance` has 5 failing cases in tests of earlier items (`CONF-ORG-002`, `CONF-ORG-005`, `CONF-ORG-009`, `CONF-ORG-011` twice). The anonymous calls of `leaving.test.ts` send no CSRF proof headers (`proofHeaders()`), which is the likely cause. They were not run on the base branch. This item's cases pass.

## Open points
- When tables owned by an organization, or files, exist (ADR-0059), the deletion must delete them in `delete_organization`, and probably become a background task: it holds the organization's lock for the whole transaction.
- The last member leaving, and the deletion of the personal organization with its account (C08), are not built.
- The frontend settings page offering the deletion is not built.

## How to check
- `mise run services:test`, then `mise run test` (886 backend tests), `mise run lint`, `mise run typecheck`, `mise run test:unit`.
- `mise run check:schema` and `mise run generate:contract` leave no diff.
- `mise run conformance`: `CONF-ORG-012` passes.

## Verification
- `mise run test`: 886 passed (backend) and 182 (scripts). `lint`, `typecheck`, `test:unit` and `check:schema` pass.
- `mise run conformance`: 5 failures in earlier items, none in this item's cases (see Findings).
- Red-test gate: the tests were written with the code, not approved before it by the arbiter; recorded here as a limit.
- Review (one round, correctness, design and risk reviewers, no blocking finding): fixed the personal-organization guard of the service (it now raises and rolls back instead of returning after two deletions), the stale `CASE-ORG-024` and `CONF-ORG-011` wording, the retention entry of the invitations, the module docstring, and the test of `CASE-ORG-034`, which now fails without the lock. Left as is: the duplicated field-error builder (three places, a shared helper is its own change) and the one-case outcome type.
