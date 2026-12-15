# ADR-0099: The values of the security headers and how the API serves the frontend

- **Status:** Proposed
- **Date:** 2026-12-12
- **Topic:** Frontend
- **Related:** completes ADR-0082 (serving the frontend) and C10 (operational basics)

## Context

C10 asks for security headers on every response (content security policy, HSTS, no MIME sniffing, frame protection, `Referrer-Policy`), and ADR-0082 gives the routing and caching rules of the built frontend. Neither fixes the values, nor says how the rules are told apart in code. Pages built later must obey the policy from their first line, so it is set now.

## Decision

- **Headers, on every response the application produces**, by one middleware (`core/security_headers.py`):
  - `Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'`. No inline script or style, no `unsafe-eval`, nothing from another origin. A page that needs an exception changes this record first.
  - `Strict-Transport-Security: max-age=63072000; includeSubDomains`, sent on every response; a browser ignores it on plain HTTP, so development is unaffected. No `preload`: that is a commitment per domain, taken by each project.
  - `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY` (older browsers; `frame-ancestors` is the policy), `Referrer-Policy: no-referrer`.
- **The interactive documentation** (`/docs`, `/redoc`), served outside production only, loads scripts and styles from a public CDN and starts with an inline script. Those two addresses get a looser policy; every other address, `/openapi.json` included, gets the strict one.
- **The frontend is served by a catch-all route added after every other route**, only when `APP_FRONTEND_DIRECTORY` names the built folder (`frontend/dist`); the application refuses to start if the folder has no `index.html`. An address under `/api` is the backend's: the router answers `404` there whatever the method, and a leading extra slash does not change that. `/healthz`, `/readyz`, `/openapi.json`, the documentation and what lies under them are reserved too: the router answers the backend's `405`, never the page. Any other method on a page address is a `405`. A file is *fingerprinted* when it is in `assets/` and its name ends with a hash of eight characters before the extension (Vite's naming): only those get `public, max-age=31536000, immutable`. Another built file and the page get `no-cache`. An address under `assets/` or ending in an extension, and absent from the folder, is a `404` with `no-store`; any other address receives the page.
- **A response the server itself produces for an unhandled exception** (a `500` written outside the application's middleware) carries no header: it is a plain-text body with no active content.

## Alternatives considered

- **A `style-src` with `'unsafe-inline'`**, which libraries of components often ask for. Not needed by the built page (Tailwind writes a file; React sets styles through the DOM, which the policy allows); refused until a page needs it.
- **Nonces or hashes for inline scripts.** Needs the page written per response, which ADR-0082 avoids so that a proxy or CDN can serve it later.
- **A strict policy on the documentation pages too**, which breaks them. The pages do not exist in production.
- **Serving files with `StaticFiles(html=True)`**: ADR-0082 already rules it out.

## Consequences

The policy is tested on the built page's source (no inline script or style) and on every kind of response, and in a browser: the end-to-end stack loads the page under it and fails on any violation the browser reports (ADR-0101). A page that fails under the policy fails there first: the first run found that zod probes for `eval` with `new Function`, which the browser reports as a `script-src` violation even though the probe is caught, so the frontend sets zod's `jitless` option.
