# feat: recheck the membership in the unit of work, limit refused organizations, mark organization answers private

- **Task ID:** 2026-12-22-2330Z_none_organization-context-hardening
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · base: main (stack 1 of 1 on feat/organization-context-hardening)
- **Feature flag:** none

## Context
ADR-0054 asks for three things the organization context had not built. First, the membership is asked again each time a route opens a block of work for an organization, under a lock, in the block's own transaction: `unit_of_work` takes a `guard` that runs first and refuses by raising, and `platform/organizations/work.py` builds it as `organization_unit_of_work(engine, context, lock=…)`, which yields the session and the role held now. A caller who left, or an organization that is gone, gets the `404` before the block's work starts (`CASE-ORG-038`). Every organization route of items, attachments, organizations, invitations and the activity page opens its block this way, with the lock it already took (`READ`, `WRITE`, or `EXCLUSIVE` for the blocks that can end a membership), so the lock order of ADR-0069 is unchanged.

Second, requests refused by `require_organization_context` are counted per account (ADR-0085), whatever organization was tried; over `APP_RATE_LIMIT_ORGANIZATION_REFUSAL_MAX` (30) in `APP_RATE_LIMIT_ORGANIZATION_REFUSAL_WINDOW_SECONDS` (900) the answer is `429` with `Retry-After`, the same for an organization that exists and one that does not. Only refusals are counted, so a member's own requests are never limited (`CASE-ORG-039`).

Third, a middleware sets `Cache-Control: private, no-store` on every answer under `/api/orgs`, replacing the plain `no-store` the routes set one by one; the generic route walk and `CONF-ORG-001` now check it on every organization operation. The behavior cases, the settings document, the API document, the generated client, the conformance tests and the backend notes follow.

## Decisions made during the work
- To confirm: the guard is a parameter of `unit_of_work` built outside `core` (core cannot import a platform module), and the role found by the guard is handed to the route, so a route no longer calls `lock_role` itself. Lock kinds keep each route's existing order: `WRITE` = organization `FOR KEY SHARE` then membership, `EXCLUSIVE` = organization `FOR UPDATE` then membership, `READ` = unlocked read. Alternative: one fixed lock in the guard, which would invert the order for removal and rename routes and risk deadlocks. A reviewer suggested yielding from inside `unit_of_work` and dropping the `guard` parameter; not done, to keep the check inside `unit_of_work` as the roadmap item words it. Agent-log: decision.
- To confirm: `READ` blocks (item list and read, attachment list and download, activity, organization read) read the membership without `FOR SHARE`, as before this change; ADR-0009 and ADR-0069 say every block locks it `FOR SHARE`. Kept as it was, not changed to a stricter lock.
- To confirm: refusals are limited at 30 per account per 15 minutes by default, with two new settings in `contract/settings.md`. A limiter that is down, or production with no secret, lets the `404` through and logs (ADR-0085, point 9). Agent-log: decision.
- To confirm: the header is `private, no-store` exactly as ADR-0054 words it, which changes the value every organization answer carried (`no-store`); the tests and case texts that named it are updated. The per-route `NO_STORE` headers under `/api/orgs` are left in place and overwritten by the middleware.
- To confirm: not done here (agent-log: assumption): the files module's transfers keep their own `_refused` check; the `429` is not declared in the API document of the organization routes; the middleware matches the raw path and ignores a `root_path`; the guard rechecks the membership only, not the session (ADR-0009 and rule 4 name both).

## Open points
- The session is not rechecked by the guard: a session ended between the dependency and a block is still served until the request ends. Needs the session's identifier in the context.
- An unexpected failure (`500`) under `/api/orgs` is answered outside the middleware and has no `Cache-Control`.
- The `429` of the refusal limit is live but not in `contract/openapi.json` for the organization routes.
- With a down limiter the log says the attempt is refused although the `404` goes through.

## How to check
- `mise run services:test`, then `uv run --locked pytest backend/tests/database/test_organization_context.py -m ""` for `CASE-ORG-001` to `CASE-ORG-006`, `CASE-ORG-038` and `CASE-ORG-039`.
- `mise run lint`, `mise run typecheck`, `mise run test`, `mise run conformance`.
- `bash /home/agent/director/dancing-foundations/ci-check.sh` runs the CI jobs.

## Verification
- The arbiter approved the two new tests (`CASE-ORG-038`, `CASE-ORG-039`): each fails without the code. Its follow-ups were applied: the route walk runs with the limit raised, the files conformance case and the case texts name the new header, an own-organization request is made before the refusals.
- Review: the design and correctness reviewers read the change. The one blocking-labelled finding (the session is not rechecked) is a limit the roadmap item does not cover, recorded above. Fixed: the unused membership-only lock (it took the membership before the organization's row), the docstrings, the case text. Left: the minor design suggestions listed above.
- Backend organization, items and attachment tests: 165 passed before the new tests, the context file 8 passed after; `ruff`, `mypy` and `lint-imports` clean. `mise run conformance` passes (28 files, 161 tests). Two full runs of the CI jobs each failed once in the sign-in rate-limit cases of `conformance/auth/rate-limits.test.ts`, a different case each time, and passed on a rerun alone: the suite's 60-second fixed window can cut its three attempts in two, which this change does not touch.
