# feat: idempotency keys on organizations and invitations, a limit per account, the empty organization deleted

- **Task ID:** 2026-12-22-0545Z_none_organization-idempotency-and-limits
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · base: Stack: 2 of 4 on feat/organization-members-api, base feat/organization-members-api
- **Feature flag:** none

## Context
Creating an organization, inviting an address and sending an invitation again take the optional `Idempotency-Key` of ADR-0068: a key sent again with the same account, route and body returns the first response and creates or sends nothing twice, and the same key with another body or route is `422` `idempotency_key_reused`. The key is claimed in the transaction of the operation, after the right to act is checked, and a refusal rolls it back so no key stays in progress. The helpers shared with items (the header, its parsing, the claim and the keeping of the response) live in `platform/idempotency/`. An account may create a team organization only while it belongs to fewer than `APP_MAX_ORGANIZATIONS_PER_ACCOUNT` (20 by default), created or joined, the personal one not counted; beyond it the answer is `409` `organization_limit_reached`, and two simultaneous creations are serialized by a lock on the account's personal organization. The last member leaving an organization (C11) deletes it with its memberships, invitations and what the features hold, after a recent proof of identity and the organization's name typed, as for a deletion; both audit events are written. The cases are CONF-ORG-011 and CONF-ORG-016 to CONF-ORG-018, CASE-ORG-028 and CASE-ORG-043 to CASE-ORG-045 of the behavior cases; the contract document, the settings, the problem code and the generated client are updated.

## Decisions made during the work
- To confirm: the `Idempotency-Key` is optional on the three routes, although ADR-0068 asks it required for an email sent to others. The previous release's frontend sends none and ADR-0082 says to add first and require one release later. Alternative: required for invitations now. Logged in the agent-log.
- To confirm: the limit counts the team organizations the account belongs to, created or joined, and gates creation only; accepting an invitation is not refused at it. Alternatives: count only the ones created; also refuse acceptance. Default 20, setting `APP_MAX_ORGANIZATIONS_PER_ACCOUNT`, from 1 to 1000. Logged.
- To confirm: the creations of one account are serialized by `FOR NO KEY UPDATE` on its personal organization's row, which conflicts with no item write. Alternative: an advisory lock, which the code does not use anywhere.
- To confirm: the last member leaving needs a recent proof of identity and the organization's name in an optional body of `POST /leave` (`422` on `name`, `403` `reauthentication_required`); `DELETE /members/{own id}` as the last member is the same `422`, having no body. C11 says "after confirmation" without saying how; the first version asked nothing and was rejected in the review as a way around the deletion's safeguards. Alternative: a distinct refusal sending the person to the deletion route. Logged.
- To confirm: a request sent again close to the invitation sending limit may be answered `429` instead of its stored answer, because the limit is counted before the transaction opens. Alternative: count only after a new claim.
- To confirm: sending again with a key after the invitation was accepted or revoked is `404`, like any sending again; the stored answer is not returned.
- To confirm: the conformance stack sets `APP_MAX_ORGANIZATIONS_PER_ACCOUNT=3` so the limit is reached with a few requests.
- The tests were written after the code, in the same pass; the arbiter judged them afterwards (below). The problem code `organization_limit_reached` is in `contract/problem-codes.json`.

## How to check
- `mise run services:test`, then `mise run test`: the cases are in `backend/tests/database/test_organization_idempotency.py`, with changes in `test_organizations.py` and `test_audit_events.py`.
- `mise run lint`, `mise run typecheck`, `mise run conformance` (`conformance/organizations/creation.test.ts`, `invitations.test.ts`, `leaving.test.ts`), `mise run e2e`.
- Or the whole of CI's jobs but the clean start: `bash /home/agent/director/dancing-foundations/ci-check.sh`.

## Verification
- Arbiter on the tests: changes needed (a destructive leave without confirmation, a concurrency test that could not fail, no test of the order of permission and claim, small test faults); all were fixed, the leave now asks for the proof and the name, the lock test holds the row, a demoted member is tested.
- Review: the correctness reviewer found the leave without the deletion's safeguards (fixed), the limit not applying to acceptance (kept, listed above), a lock order that could deadlock with the items' writes (fixed with `FOR NO KEY UPDATE`) and test gaps (fixed); the design reviewer found no blocking point; the items route now uses the shared helpers and the helper module was renamed to avoid the name of a well-known library. Not done: moving the member routes out of the 660-line `routes.py`, and a shared builder of field errors.
- Backend tests of the touched areas: 198 passed after the last change. Full check: `bash /home/agent/director/dancing-foundations/ci-check.sh` ends with `ci-check: every job passed` (lint, typecheck, unit, web build and tests, migrations, secrets, dependencies, database, schema, services, compatibility, image and its scan, conformance and end-to-end).
