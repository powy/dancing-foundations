# feat(backend): add the organization context dependency

- **Task ID:** 2026-12-16-0815Z_none_organization-context
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 53 of 66 on build/services-and-roles, base feat/permission-function
- **Feature flag:** none

## Context
Every route under `/api/orgs/{organization_id}` now goes through one dependency, `require_organization_context` of `platform/organizations`, exported by its `api.py` (ADR-0054). It reads the signed-in session, looks up the account's membership in the organization of the path in one query, and returns an immutable `OrganizationContext` with the organization, the account and the role. A request with no usable session is a `401`; a non-member and an unknown organization get the same `404` `not_found`, with `Cache-Control: no-store` and the same single query. The reading of the session moves from `platform/accounts` to `core/current_session.py`, so the organizations module can use it without importing the accounts module, which imports it. The accounts' routes behave as before. A generic test walks the application's API document and calls every operation under an organization, with a request otherwise valid, as a signed-in non-member, and expects `404`; a second one checks that every such route depends on the context. The conformance suite reads the same document and checks that each of those operations declares `401` and a `not_found` `404` and answers `401` without a session. Neither test needs a line for a route added later. No organization route exists yet: the tests mount probe routes of their own, one per method, and the conformance walk is empty until the first real route lands. The behavior cases are `CONF-ORG-001` and `CASE-ORG-001` to `CASE-ORG-006`.

## Decisions made during the work
- To confirm: the session reading moved to `core/current_session.py` (`require_session`, `session_token_of`), with the accounts' modules importing it from there. The two platform modules may not import each other in a cycle and accounts already imports organizations. Alternative: copy the cookie reading into organizations, which would let the two drift. Recorded in the agent-log.
- To confirm: no real organization route is added here; creating and reading an organization belong to later items. The generic test proves itself on probe routes mounted in the test application. Alternative: a minimal `GET /api/orgs/{organization_id}`. Recorded in the agent-log.
- To confirm: three parts of ADR-0054 are not built and are written down in the module's docstring and in `backend/AGENTS.md`: the second membership check, with a shared lock, each time a route opens a unit of work (it changes `unit_of_work` and needs an `UPDATE` grant on `memberships`); the rate limiting of repeated foreign `404`s (ADR-0085), whose refusals are only logged; and `Cache-Control: private, no-store` on the successful answers. All three are due before the first organization route that writes. Recorded in the agent-log.
- To confirm: `organization_id` is typed as a UUID in the path, so a malformed identifier is a `422` `validation_failed` and not a `404`. An identifier that is not a UUID names no organization for anyone, so it reveals nothing. Alternative: read a string and answer the same `404`.
- To confirm: `OrganizationContext` also carries `account_id`, beyond the `(organization_id, role)` of the record, since services will need the actor.
- To confirm: `CONF-ORG-001` is a conformance case that sees only the document and the answers without a session; the non-member side needs an account, which this stack's lack of a mail server prevents, so it is `CASE-ORG-002` and `CASE-ORG-005`.

## Findings
- The existing test `test_every_route_names_its_operation` walks `app.routes` and looks for `APIRoute`; with the pinned FastAPI (0.168) included routers are nested, so it finds none and passes without checking anything. The new tests open the nested routers. The older test, and any other that walks `app.routes`, should do the same.
- Review round 1 found that the generic checks matched only paths below `/api/orgs/{organization_id}/`, missing the organization's own address, and that the conformance check read the problem code where the document only holds a reference; both are fixed and covered.

## Open points
- `NO_STORE` is still defined in several accounts modules; they could all use the one of `core/current_session.py`.
- A route that uses both `require_session` and the context opens two short transactions; one block could do both reads.

## How to check
- `mise run services:test`, then `mise run lint`, `mise run typecheck`, `mise run test:unit`, `mise run test`.
- The tests are `backend/tests/database/test_organization_context.py` and `conformance/organizations/context.test.ts`.
- The conformance suite against the production image (`mise run conformance`) was not run here, since it needs the image build; only its walk and reference tests were run, with `CONFORMANCE_BASE_URL` unset to a live stack. To verify on GitHub: the `conformance` job passes.

## Verification
- `mise run lint`, `mise run typecheck`: green. `mise run test:unit`: 182 passed. `mise run test`: 782 backend tests passed and the behavior-case coverage check passed.
- Conformance: the two tests that need no stack (the walk, the problem reference) passed; the other two are empty until a route exists.
- Red-test gate: the tests were written with the code; the arbiter was not asked.
- Review: a correctness and a risk reviewer, one round. Blocking findings: the organization's own route not matched (fixed, with a probe on that path), the problem code not found through its reference (fixed), and the unbuilt second check (recorded above as deferred). Minor findings fixed: the log line's fields, the tolerant request building, the stale `AGENTS.md` notes. Minor findings left: the cache header, the two transactions and the repeated `NO_STORE`, listed above.
