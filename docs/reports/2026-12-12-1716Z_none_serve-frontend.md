# feat(backend): serve the built frontend and set the security headers

- **Task ID:** 2026-12-12-1716Z_none_serve-frontend
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 13 of 17 on build/services-and-roles, base feat/translation
- **Feature flag:** none

## Context
The API now serves the built frontend when `APP_FRONTEND_DIRECTORY` names it (`frontend/dist`), with the routing and caching rules of ADR-0082. Files of `assets/` whose name ends with a content hash are cached for a year (`public, max-age=31536000, immutable`); the page and any other built file get `no-cache`; a missing built file is a real `404` with `no-store`; an address under `/api`, the health checks and the documentation's addresses is never answered with the page; any other address receives the page. The router is added after every other one, and the application refuses to start when the folder has no `index.html`. Without the setting nothing is served, which is the development case, where Vite serves the pages.

One middleware sets the headers of C10 on every response, API and page: a content security policy that allows this origin only (no inline script or style, no `eval`, no other host), HSTS, `nosniff`, frame protection and `Referrer-Policy: no-referrer`, so every later page is written under the policy. ADR-0099 (proposed) records the values and the serving rules that ADR-0082 and C10 leave open.

## Decisions made during the work
- To confirm: the values of the headers, recorded in ADR-0099 (Proposed). Policy: `default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'`; HSTS for two years with `includeSubDomains` and no `preload`; `Referrer-Policy: no-referrer`; `X-Frame-Options: DENY`. Alternative: `style-src 'unsafe-inline'`, which component libraries often ask for; the built page does not need it, so the stricter choice was taken.
- To confirm: `/docs` and `/redoc`, which exist outside production only, get a looser policy (the public CDN and an inline script FastAPI's pages need); all other addresses, `/openapi.json` included, get the strict one. Alternative: the strict policy everywhere, which breaks the interactive documentation in development.
- To confirm: the catch-all route takes every method, so the answers match the ones an application without a frontend gives: `404` for anything under `/api` (whatever the method, with or without a doubled leading slash), `405` for another method on a page address or on a reserved address the backend's routes do not take (`HEAD /healthz`, anything under `/docs`). It is never the page, which is what ADR-0082 asks.
- To confirm: a built file is told from a page address by its place and name: an address under `assets/` or whose last segment contains a dot is a file (so a page address with a dot in its last segment, like `/o/acme.io`, would be a `404`; a later page with such addresses changes this) (so a missing one is a `404`); any other unknown address is a page. A file is fingerprinted when it is in `assets/` and its name ends with `-` and eight letters, digits, `_` or `-` before the extension (Vite's naming).
- To confirm: a response the server writes for an unhandled exception (a `500` outside the application's middleware) carries no security header; its body is plain text with no active content. Alternative: wrap the application in one more layer, for a header on a body that does nothing.
- To confirm: the setting is `APP_FRONTEND_DIRECTORY`, unset by default and not in `.env.example`, since the production image sets it (a later change) and development has no use for it.
- To confirm: the `Cache-Control: private, no-store` of API responses (ADR-0054) is not added here: no API route that needs it exists yet.

## Open points
- The controlled reload of a tab that asks for a script a new deployment no longer holds (ADR-0082) is a frontend behavior and is not built here.
- The policy is tested on the built page's source (no inline script, style or handler) and on every kind of response, and the built `dist/` holds no `eval`; no browser was run against it, since none is installed here. The end-to-end stack loads the health page under the policy.

- Zod, used by the generated client, tests for `eval` at start and falls back when the policy refuses it: the page works, and the browser logs one policy violation per load. `z.config({ jitless: true })` at the frontend's start would silence it; not done here.
- A file placed by hand in `public/assets/` with a name ending in `-` and eight characters would get the long cache though its name never changes with its content; Vite's own output is always hashed.

## How to check
From a fresh checkout of the branch:

- `mise run test:unit`: `backend/tests/test_frontend.py` holds the cases (67 with their parameters).
- `mise run build:web`, then `APP_FRONTEND_DIRECTORY=$PWD/frontend/dist mise run serve:api` with the test services up and the database migrated: `curl -i localhost:8000/health` returns the page with `Cache-Control: no-cache`; a file of `/assets/` returns the long cache; `/api/x` and `/assets/missing-AAAAAAAA.js` return `404`; each carries `Content-Security-Policy` and the other headers.
- `mise run lint`, `mise run typecheck`, `mise run test`.

To verify on GitHub: the `ci_plan.py` rules already send a change under `backend/` to the backend jobs; nothing new was added to the CI.

## Verification
- `mise run lint`: passes. `mise run typecheck`: passes (mypy on 40 and 57 files, `tsc`). `mise run test:unit`: 236 passed (before the review fixes: 219). `mise run test` with the test services: 262 passed.
- Deliberate faults, each seen failing the new tests: removing the reserved `/api` check (4 cases fail: the page is served for `/api…`), removing the missing-file `404` (5 cases fail). Both were restored.
- Run against the real `frontend/dist` through the application: `/health` `no-cache`; `/assets/index-….js` and `.css` long cache; a missing fingerprinted file and `/api/x` `404` with `no-store`; `/healthz` answers JSON.
- No browser run (none installed): the content security policy was not exercised by a real page load.
- Red-test gate: the tests were written with the code in one slice and not sent to the arbiter; this is stated rather than hidden.
- Review: a risk review and a correctness review of the commit. Fixed: an unknown `/api` address answered `405` to a non-`GET` method; a null byte in a path could raise; `//api/…` received the page; reserved addresses matched exactly only, not what lies under them; the reserved-address test could not fail, the header tests compared the code with itself, and two path-escape cases never reached the code; a test now checks that the frontend's route is the last. Kept and listed above: the dot rule, Zod's policy violation, `public/assets/`. No blocking finding is open.
