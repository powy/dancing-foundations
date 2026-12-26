# feat(auth): accept a bearer token on every authenticated route

- **Task ID:** 2026-12-25-0325Z_none_bearer-transport
- **Spec / slice:** docs/specs/MOB-mobile-app.md, slice MOB-S4 (part: a bearer token is accepted on every authenticated route)
- **Ticket:** none
- **PR:** none yet · Stack: 3 of 36 on docs/mobile-spec-documents, base feat/bearer-sign-in
- **Feature flag:** none

## Context
The bearer sign-in returned a token that no route read. Now every route that needs a session accepts it as `Authorization: Bearer <token>` while `APP_BEARER_SESSIONS_ENABLED` is on; the setting stays off by default (MOB-R11).

- A token is looked up together with the transport it came by, so a bearer token sent as the session cookie is refused, and the reverse. This closes the first open point of the bearer sign-in's report.
- A missing, malformed, unknown, expired or ended token gets the same `401`, with `WWW-Authenticate: Bearer`.
- A token together with the session cookie is still refused with `400`, before routing.
- The token is in no log line and no span (MOB-R12).

It follows ADR-0107, still proposed. Bearer sessions still have the cookie session's lifetimes, and a request without `Origin` is still refused; both are later parts of the slice.

## Decisions made during the work
- To confirm: a sign-out ends the session of a bearer token even while the setting is off, and every backend must do so (`CONF-MOBILE-009`).
  Otherwise it answers `204` and the session comes back when the setting is turned on again. Alternative: read no bearer token at all while off. Recorded in the agent-log.
- To confirm: turning the setting off refuses the tokens already issued, with a `401` that names no scheme; those not signed out work again if it is turned back on before they expire. Recorded in the agent-log.
- To confirm: while the setting is on, every `401` for lack of a session carries `WWW-Authenticate: Bearer`, for a browser's request too, but not the `401` of a sign-in. Browsers show no dialog for this scheme. Recorded in the agent-log.
- To confirm: a request that changes state still needs `Origin` and `X-CSRF-Protection` with a bearer token. Recorded in the agent-log.
- To confirm: a sign-in by the cookie route leaves alone the session of a bearer token it carries, as the bearer sign-in leaves a cookie's. Recorded in the agent-log.
- To confirm: `Authorization`, `Cookie` and `Set-Cookie` are always redacted in spans.
  The telemetry library can be told by environment variables to record headers; the operator's own list of headers to redact still applies. Recorded in the agent-log.
- The authentication package takes the transport as a keyword whose default is the cookie. A caller that forgets it finds cookie sessions only, and the code of the base branch keeps working with this package. Recorded in the agent-log.
- Several `Authorization` headers in one request are no session: none is chosen (`CASE-MOBILE-003`).

## Open points
- The API document declares no security scheme, for the cookie or for the token, and no `WWW-Authenticate` header. To decide for both transports together, since the document is a public contract.
- `POST /api/auth/reauthenticate` has no attempt limit, and ADR-0085 does not list it. It is older than this change, but someone holding a stolen token could guess the password there.
- Sign-out and the other routes that clear the cookie still send that `Set-Cookie` to a bearer client, which ignores it.
- The operator API's refusal of bearer tokens (ADR-0107, point 11) is not covered here, nor is the fate of the other sessions after a sensitive change (point 4).

## How to check
- `mise run conformance`: `conformance/auth/bearer-transport.test.ts` walks every operation of the API document that needs a session, on the production image.
- `mise run services:test`, then `uv run --locked --directory backend pytest -m "database or not database" tests/database/test_bearer_transport.py`: the logs, the spans, a repeated header.
- To read first: `backend/src/app/core/current_session.py`, then the `transport` filters in `reauthentication.py` and `session_store.py` of the package.

## Verification
Tests first: they failed for the expected reasons before the code. At the red-test gate the arbiter had one constant corrected, a token that was not in canonical form, then approved them.

Review: correctness, design and risk reviewers, a general review by another model, then the arbiter. One blocking finding, from the general review: the package's first signatures took a token object, so the code of the base branch, which CI runs with this package, failed on every request with a session. Reproduced, then fixed. Thirteen minor findings were corrected and two deferred (the first two open points). The tests added for the sign-out with the setting off and for the header capture were seen failing first. Because the blocking fix touched authentication, the risk reviewer read the corrections again and found nothing.
General review: done

The project's check passed on the corrected code: lint, types, unit, frontend (175) and database tests (1,367 in the backend, 200 in the authentication package), the schema, conformance (228) and the end-to-end smoke test; only this report and its link in the spec were written after it. Its last line: "every job of the fast check passed; left to GitHub's CI: dependencies,services,compatibility,image,image-scan,e2e (the smoke test ran)". The compatibility job was run by hand on the same package code: the 1,325 tests of the base branch passed. So was the unchanged consumer application (11).

Size: 670 added lines without this report, above the target of 400: about 410 are tests.
