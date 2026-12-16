# feat(auth): add the session and CSRF contracts and the three-browser cookie test

- **Task ID:** 2026-12-15-1904Z_none_sessions-and-csrf
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 36 of 66 on build/services-and-roles, base feat/password-hashing
- **Feature flag:** none

## Context
The session and CSRF contracts of ADR-0018 are built as pure decisions in the authentication package: the token form and its stored SHA-256, the session cookie of production and of development with its Set-Cookie values, absolute and idle expiry with a bounded last-seen update, which credentials a request carries, and the Origin and custom-header check. The backend applies them in a guard that runs before routing on every address under /api: a session cookie together with an Authorization header is refused with bad_request, and a request that can change state without the application's own Origin and the header X-CSRF-Protection: 1 is refused with csrf_failed, sign-in and sign-out included. The session cookie and lifetimes are settings, and production refuses to start with anything but __Host-session with Secure. The frontend's client adds the header in its one interceptor. The contract gains the CONF-SESSION and CASE-SESSION cases, the code csrf_failed, four settings and the token vectors, and the conformance suite proves the guard black-box. The end-to-end suite now runs Firefox and WebKit for the session cookie test and proves the CSRF contract in the three real browsers through the HTTPS proxy. No session is stored or read yet: sign-in does that.

## Decisions made during the work
- To confirm: the custom header is `X-CSRF-Protection: 1`. ADR-0018 asks for "a mandatory custom header" without a name; presence with the value 1 is the check. The alternative was a token the server issues, which needs a route and a cookie that do not exist yet.
- To confirm: the Origin header is required on every unsafe request, with no fallback to Referer, and it is compared with the scheme and host the request arrived at (Host header, forwarded scheme from the trusted proxy, default port and letter case normalized). The alternative was a configured public origin; it avoids depending on the proxy keeping Host, and can be added if a deployment needs it.
- To confirm: every unsafe request under /api is checked, whatever credentials it carries, since bearer tokens are not issued yet; the exemption for bearer requests, and a place for webhooks outside /api, come with their items.
- To confirm: a cookie with an Authorization header answers 400 bad_request, a refused CSRF check 403 csrf_failed (a new public code, status 403, title "Request refused"). The alternative was one new code for the bearer conflict.
- To confirm: the cookie defaults are production's (`__Host-session`, Secure) and development sets the plain name `session` without Secure in the dev:api task; backend tests keep the production form, so the first sign-in test must set the plain one. The alternative was a default that depends on the environment, which weakens "a process with no configuration is a production one".
- To confirm: the settings APP_SESSION_COOKIE_NAME, APP_SESSION_COOKIE_SECURE, APP_SESSION_ABSOLUTE_LIFETIME_SECONDS (90 days) and APP_SESSION_IDLE_LIFETIME_SECONDS (14 days) were added, with a boolean type in contract/settings.md read strictly as true, false, 1 or 0.
- To confirm: last_seen_at is due for an update after 5 minutes. ADR-0018 says "a bounded frequency" without a number.
- To confirm: the cookie test of ADR-0082 itself cannot pass yet, since it signs in through the real flow. It is written and marked fixme, and the item that builds sign-in enables it. What runs now in Chromium, Firefox and WebKit is the CSRF contract through the HTTPS proxy. A route that sets a cookie only for the test was refused.
- To confirm: the Playwright container mounts the whole repository (as the conformance container does), because the workspace's node_modules for e2e links to the root one and the suite could not start; this fixes a break from the workspace move.
- To confirm: the session cookie is the only transport read; the cookie is read only through `cookie_token`, which treats two cookies of the name as none.
- To confirm: the made-up token vector in contract/auth-vectors.json has an exception in .betterleaksignore (reason and expiry), as the password vectors have.
- To confirm: the package's tests now write their req identifiers in a JUnit report that `mise run test` passes to the case coverage check with the backend's, since CTR-R13 allows a CASE- to be proved in the package.

## Open points
- Sessions are not stored or read; the token, expiry and cookie functions have no caller until sign-in.
- The test environment keeps the production cookie form; the first sign-in test in the backend sets the plain name.
- CONF-ERR-011 is qualified: an unsafe request without proof under /api is answered 403 before routing.
- The Origin comparison fails closed behind a proxy that rewrites Host or when APP_TRUSTED_PROXY_ADDRESSES is wrong, and every unsafe request is then refused. A configured public origin is the remedy if a deployment needs it.
- frontend/tests/rules.test.ts has 8 failing dependency-cruiser tests in this environment, before and after this work.

## How to check
- `mise run lint`, `mise run typecheck`, `mise run test:unit`, `mise run test` (needs `mise run services:test`).
- `mise run conformance` runs the CONF-SESSION cases against the production image; `mise run e2e` runs the CSRF contract in the three browsers (needs Docker).
- To verify on GitHub: the conformance and end-to-end jobs.

## Verification
- lint and typecheck pass; test:unit 734 backend and scripts tests and 90 package tests; `mise run test` 515 backend tests and 90 package tests, with the case coverage check passing; conformance 44 tests; e2e 7 passed and 3 skipped (the cookie test, one per browser).
- test:web: 55 passed, 8 failed in tests/rules.test.ts, which also fail without this work.
- Red-test gate: the tests were written with the code, not before; the arbiter was not consulted on them, as the review had no blocking finding to triage.
- Review: three reviewers (correctness, design, risk), no blocking finding. Fixed: the guard reads the address as routing does (root path and repeated leading slashes), the origin is normalized (case, default port), the boolean setting is strict, the generic 403 code is tested, the contract wording of the cookie case and CONF-ERR-011, the conformance scheme and HEAD cases. Left as minor: the shared cookie-parsing helper, a distinctive development cookie name, the mount of the repository as read-write in the e2e container, the frontend test through the configured client.
