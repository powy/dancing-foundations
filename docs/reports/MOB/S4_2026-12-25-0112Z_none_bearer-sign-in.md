# feat(auth): sign in with a bearer token, off by default

- **Task ID:** 2026-12-25-0112Z_none_bearer-sign-in
- **Spec / slice:** docs/specs/MOB-mobile-app.md, slice MOB-S4 (part: the bearer sign-in route, off by default, with the client name kept on the session)
- **Ticket:** none
- **PR:** none yet · Stack: 2 of 36 on docs/mobile-spec-documents, base docs/mobile-spec-documents
- **Feature flag:** none

## Context
A mobile application cannot rely on the session cookie: it needs the session's token itself, to keep in the device's secure storage. This change adds `POST /api/auth/sign-in/bearer`, which checks the password exactly as the cookie route does, with the same limits, counters and refusals, and returns the token and its expiry instead of setting a cookie. The route answers `404` unless `APP_BEARER_SESSIONS_ENABLED` is on; it is off by default (MOB-R11, first half).

The application names itself at sign-in ("Pixel 9, Android 16"), and the name is kept on the session in the new column `sessions.client_name`, so that a list of open sessions can be read later (MOB-R28). No device identifier is accepted or stored.

This is the first part of slice MOB-S4 and follows ADR-0107, which is still proposed. No route reads the token from an `Authorization` header yet, so the setting stays off in production until the rest of the slice is there.

## Decisions made during the work
- To confirm: a bearer sign-in leaves alone the session of a cookie the request carried.
  The cookie route ends it, but a bearer answer sets no cookie and could not clear the old one. Alternative: end it, and leave the browser with a dead cookie. Recorded in the agent-log.
- To confirm: `client_name` is required, trimmed, 1 to 100 characters, with no control character, and the database checks the length too.
  ADR-0107 gives no limits. The database check takes two migrations (added `NOT VALID`, then validated) where the record speaks of one. Alternatives: an optional name; no check in the database. Recorded in the agent-log.
- To confirm: the setting is named `APP_BEARER_SESSIONS_ENABLED`, and `mise run dev` turns it on for development.
  ADR-0107 named `.env.example`, but a value in `.env` would also reach the tests, which need the default. That sentence of the record, still proposed, is corrected here. Recorded in the agent-log.
- To confirm: the address is `/api/auth/sign-in/bearer`, the default answer to MOB-Q20. Recorded in the agent-log.
- To confirm: one long-lived token and no refresh token, the default answer to MOB-Q6.
- To confirm: the cases are `CONF-MOBILE-001` to `CONF-MOBILE-004` and `CASE-MOBILE-001`, with their tests in `conformance/auth/`.
  ADR-0124 gives the issuance of bearer tokens to the area `MOBILE` but names a `mobile/` folder; the spec's slice names `conformance/auth/`. An identifier cannot change area once merged. Recorded in the agent-log.
- To confirm: until bearer sessions have lifetimes of their own, they take the cookie session's (90 days at most, 14 days idle).
- The two routes share their steps through `sign_in_with_password`, so their limits and refusals cannot drift apart. The transport and the client name travel in one value (`BearerClient`), so a bearer session cannot lack its name.
- The case "off" of the conformance suite runs on the second process of its stack, which keeps the default.

## Open points
Before the setting is turned on in production:
- **A bearer token sent as the session cookie is accepted.** `find_current_session` and `end_session` do not look at the transport of the session, against contract point 1 of ADR-0107. The change that reads the `Authorization` header has to filter both on it, with a case for each direction. `transport` is already stored, so sessions opened before that change are covered.
- A request without an `Origin` is still refused with `403`, before the route: a native client has to send one until contract point 5 is built, which changes `CONF-SESSION-001` and `CONF-AUTH-006`.
- MOB-R12 (the token in no log and no span) has no test yet; it comes with the routes that read the token. The token is left out of the `repr` of the objects that hold it.

Also:
- ADR-0018, accepted, still says that issuing bearer tokens is not built. ADR-0107 says how its status line changes once ADR-0107 is accepted.
- Another unmerged change, the re-authentication by an email code, adds revisions to the same migration series on the same parent (`d7f3b0a15e29`). Whichever merges second points its `down_revision` at the other's last revision, and updates the series head in `test_migrations.py`, `test_startup.py` and `test_worker.py`.
- The routes of the identity provider also answer an undeclared `404` when they are off (`oidc_routes.py`). Not touched here.

## How to check
- `mise run services:test`, then `uv run --locked --directory backend pytest tests/database/test_bearer_sign_in.py`: the route off and on, what is stored, the refusals.
- `mise run conformance`: `conformance/auth/bearer-sign-in.test.ts` proves the same from outside, on the production image.
- `env BASE=docs/mobile-spec-documents mise run lint:migrations`: the two migrations pass Squawk.
- By hand, with `mise run dev` and an account: `curl -i http://localhost:8000/api/auth/sign-in/bearer -H 'Origin: http://localhost:8000' -H 'X-CSRF-Protection: 1' -H 'Content-Type: application/json' -d '{"email": "…", "password": "…", "client_name": "Pixel 9, Android 16"}'` answers the token and no `Set-Cookie`. The port is `API_PORT`, and the origin has to be the address called.

## Verification
Tests first: the route's tests failed with `404` before the code. The arbiter asked for three additions at the red-test gate (the same hashing work for every refusal, an unknown field and a password too long, the character U+007F in a name) and approved the tests with them; these three were written with the code, so they were not seen failing.

Before the review: backend 1,365 tests passed, conformance 217, the consumer application 11, and lint, types and the migration lint passed.

Review: correctness, design and risk reviewers, and a general review by another model, then the arbiter. No blocking finding. The general review raised two as P1, the token accepted as a cookie and the missing `Origin`; the arbiter downgraded both, since the route is off by default and each belongs to a later part of the slice. Its P3, the generated client checking the length of a name before trimming it, was rejected as the repository's existing pattern. Corrected after the review: the `404` declared in the API document, the cases moved to the area `MOBILE`, the provider sign-in passing the bearer client on, a backend test that repeated a conformance case removed with the arbiter's approval, and three texts.
General review: done

The project's check passed after the corrections: lint, types, unit, frontend and database tests (1,364 in the backend, 191 in the authentication package), the migrations and the schema, the code of the base branch on the new schema (1,307), conformance (217) and end-to-end (24); only this paragraph was written after it. Its last line: "every job of the fast check passed; left to GitHub's CI: dependencies,services,image,image-scan".

Size: 715 added lines without the generated files and this report, above the target of 400: more than half are the tests of the route, from inside and from outside.
