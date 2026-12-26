# feat(auth): give bearer sessions their own lifetimes

- **Task ID:** 2026-12-25-0523Z_none_bearer-lifetimes
- **Spec / slice:** docs/specs/MOB-mobile-app.md, slice MOB-S4 (part: bearer sessions have their own idle and absolute lifetimes)
- **Ticket:** none
- **PR:** none yet · Stack: 4 of 36 on docs/mobile-spec-documents, base feat/bearer-transport
- **Feature flag:** none

## Context
A bearer session had the lifetimes of a cookie session, so a phone used once a month was signed out after 14 days. It now lives one year from its sign-in and 90 days without a request, by two settings: `APP_BEARER_SESSION_ABSOLUTE_LIFETIME_SECONDS` and `APP_BEARER_SESSION_IDLE_LIFETIME_SECONDS` (MOB-R11, ADR-0107, still proposed). A cookie session keeps its 90 and 14 days. The purge of expired sessions follows the lifetimes of each transport.

An email change confirmed with a bearer token ends the account's other sessions, of both transports, and keeps that one, since its token cannot be replaced in place. Without such a token, the sessions stay as they are, as before.

Compatibility: a process now refuses to start when an idle lifetime is above the absolute one of the same transport, for the cookie too. A deployment that set `APP_SESSION_ABSOLUTE_LIFETIME_SECONDS` under 14 days and left the idle lifetime at its default must set both. The configuration check, the diagnostics and the operations command line now name the settings that contradict each other; they named none.

## Decisions made during the work
- To confirm: an email change ends the other sessions only when the request that confirms it carries a usable bearer token of the account (`CASE-MOBILE-005`).
  ADR-0107 (contract point 4) does not say which request must carry it. The link opens a web page, so a change asked from the mobile application and confirmed in a browser ends no session. Alternatives: store the session that asked with the link, which adds a column; or end every session after any email change. Recorded in the agent-log.
- To confirm: a password reset by link still ends every session, bearer ones included, and linking a provider ends none.
  C02 says so for the reset, and the record names only the password and the email. No route changes a password while signed in yet: it must apply the same rule when it is built. Recorded in the agent-log.
- To confirm: the start-up refusal covers the cookie's two settings as well, and applies whether or not bearer sessions are on.
  The record speaks of the four settings. Alternative: the bearer pair alone, which refuses no existing deployment. Recorded in the agent-log.
- To confirm: the text of MOB-R11 now names the lifetimes and what an email change ends. Only the contract table of the specification said it. Recorded in the agent-log.
- To confirm: the lifetimes themselves, 90 days and one year, are the default answer to MOB-Q6, which is still open.
- To confirm: a changed idle setting applies to the sessions already open, while their absolute expiry stays the one stored at sign-in. The idle expiry is computed when a session is read (`contract/stored-formats.md`). Recorded in the agent-log.
- `Settings.session_lifetimes` takes the transport with no default, so a caller cannot use the other transport's lifetimes by omission.

## What was tried
The confirming session was first read in a transaction of its own, before the change. A refused change then still recorded a use of the session, and a sign-out in between still ended the others. It is now read after the address is written, in the same transaction.

## Open points
- The kept session's row can be locked while the others are deleted. A sign-out everywhere at the same instant could, rarely, deadlock with it; PostgreSQL then aborts one of the two.
- The page the link opens, `/confirm-email`, does not exist yet. The first point to confirm is best settled with it.

## How to check
- `mise run conformance`: `CONF-MOBILE-011` (a cookie session ends while the bearer one goes on) and `CONF-MOBILE-012` (the email change), in `conformance/auth/bearer-transport.test.ts`.
- `mise run services:test`, then `uv run --locked --directory backend pytest -m "database or not database" tests/database/test_bearer_lifetimes.py tests/database/test_purges.py tests/test_settings.py`.
- The refusal: `APP_BEARER_SESSION_IDLE_LIFETIME_SECONDS=31536001 uv run --locked --directory backend python -m app.check_configuration` names both settings and exits with 1.
- To read first: `complete_email_change` in `packages/auth/src/foundation_auth/email_change.py`, then `session_lifetimes` in `backend/src/app/core/config.py`.

## Verification
Tests first: the backend tests failed for the expected reasons before the code; the conformance cases were not run before it. At the red-test gate the arbiter asked for one more test, that the purge task itself reads both settings, and for smaller changes. All were made, and the added test was seen failing.

Review: correctness, design and risk reviewers, a general review by another model, then the arbiter. No blocking finding. One finding was rejected (sessions already idle for more than 14 days work again under the new default: bearer sessions are unreleased and off by default). The others were accepted as minor and corrected or recorded above; the three faults of behavior among them were first reproduced by a failing test.
General review: done

The project's check passed on the final code; only this report and its link in the spec were written after it: unit tests (765 in `scripts/`, 694 in the backend, 200 in the authentication package), frontend (175), database tests (1,394 in the backend), conformance (230) and the end-to-end smoke test. Its last line: "every job of the fast check passed; left to GitHub's CI: dependencies,services,compatibility,image,image-scan,e2e (the smoke test ran)". Run by hand besides: the base branch's tests with this authentication package (1,328 passed) and the unchanged consumer application (11 passed).

Size: about 700 added lines without this report, above the target of 400: about 520 are tests.
