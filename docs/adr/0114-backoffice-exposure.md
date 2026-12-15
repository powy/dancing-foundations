# ADR-0114: Backoffice exposure: its own address, served by a second entry point of the backend's image

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Operations
- **Priority:** P1 (the address, the cookie and the route prefix are contract for three backends and for every deployment)
- **Related:** spec decision BKO-D2. When accepted, it changes ADR-0081 (the application's role is also used by the backoffice process) and extends ADR-0082 (the image holds a second built interface and a second entry point); their status lines then say so

**What is decided.** From where the operator API and the backoffice's pages are served, relative to the public application, and which protections stand in front of them. The answer must hold for each interchangeable backend (FastAPI, Nest.js, Rust).

| Option | Pros | Cons |
| --- | --- | --- |
| **A second entry point of the backend's image, on its own address (chosen).** The image is started with another command, as the worker is. That process serves the operator API under `/api/operator` and the backoffice's built files, and nothing else. The public process serves no operator route | The public address serves no operator route; a script injected into the public application cannot use an operator's session, which lives on another origin with its own cookie; a project keeps the backoffice off the internet with one network rule; one image and one version, so both processes always run the same code and schema; the single-origin rule of ADR-0018 holds, so no CORS and no cross-site cookie | One more process to deploy and watch; a second address and certificate; each backend must provide the second entry point |
| The same process and address: operator routes under `/api/operator`, pages under `/backoffice` | Nothing more to deploy | A flaw in the public application's pages reaches the operator's session, since the origin is the same; operator routes are served to the whole internet and protected only by the permission check; the backoffice's files ship with the public ones |
| A static bundle on its own address (a file host or CDN), calling the operator API on the public API's address | The backoffice is deployed alone; no second backend process | The session cookie becomes cross-origin: CORS with credentials, and a cookie that cannot keep the `__Host-` prefix and `SameSite` protection of ADR-0018; operator routes are again on the public address |
| A separate service with its own repository and image | Full separation, its own release rhythm | It needs the services' code, so it either calls operator routes on the public API or duplicates rules; two versions to keep compatible with one schema, times three backends |

**Justification.** Separating applications of different trust levels by host name is the established practice (OWASP ASVS 5.0, requirement 3.5.4), and the cookie of ADR-0018, which carries no `Domain`, is then separate by itself. The worker already shows how the foundation does this: one image, several commands. The cost is one process; the gain is that the most powerful routes are not served where the public can call them. ASVS 8.4.2 asks that administrative interfaces have several layers of protection and that network location is never the only one: rules 6 and 7 follow it.

**What this guarantees, stated precisely.** Operator routes are not exposed on the public address, and a script running in the public application's origin cannot use an operator's session. It is not a protection against a compromise of the public process: that process holds the same code and, by default, the same database role.

**Rules.**

1. **Two assemblies in every backend.** The public assembly mounts the public API. The backoffice assembly mounts the operator API (ADR-0190) and serves the backoffice's built files. A test compares the two route tables: nothing under `/api/operator` in the public one; in the backoffice one, nothing but `/api/operator`, the health addresses and the static files. The conformance suite (ADR-0124, in `conformance/`) checks the same from outside: the public address answers `404` to every path of the operator API's document, `contract/openapi-operator.json`. The second entry point, the host-name check, the cookie and the health addresses are part of the process interface every backend provides (ADR-0123): they are rules a backend in any language follows, not a second FastAPI module.
2. **Its own address.** A host name of its own (for example `backoffice.example.com`), never a path of the public one. The operator API is under `/api/operator` on that address: the prefix makes an operator route recognizable in a log, a metric, a proxy rule and a test.
3. **Each process serves only its own host names.** The accepted host names are configuration; a request for another host is refused before any route, except the health addresses of ADR-0080. A routing mistake in front of the application then cannot serve operator routes under the public name. This is one new required setting for the public process too.
4. **The cookie.** In production `__Host-operator-session`, with `Secure`, `HttpOnly`, `Path=/`, no `Domain`, and `SameSite=Strict`: nobody arrives in the backoffice from a link that must already be signed in, so the stricter value costs nothing. A name different from the public cookie keeps the two apart in development too, where both run on `localhost` and cookies ignore the port.
5. **Requests from the backoffice's own pages only.** Every request to `/api/operator`, reads included, must carry `Sec-Fetch-Site: same-origin`; a request without the header or with another value is refused. Unsafe methods also pass the Origin check and carry the custom header of ADR-0018. There is no CORS configuration at all: no other origin is ever allowed. Fetch Metadata is available in every current browser (since March 2023) and OWASP accepts it as a primary defense with the Origin check as fallback; the backoffice supports current browsers only.
6. **The backoffice's own sign-in is required in every case** (ADR-0116). A network location proves nothing about a person. The operator cookie is the only credential: the operator API never accepts the bearer transport of ADR-0107 (mobile sessions, proposed separately and not yet in the repository), in any backend.
7. **Network restriction is a second layer.** Two means, both optional, both decided with the host (ADR-0040): a private network or an identity-aware proxy in front of the backoffice address; and a setting of the backoffice process, `OPERATOR_ALLOWED_NETWORKS`, a list of address ranges outside which every request receives `404`. The setting is empty by default. Like the other operator settings (`OPERATOR_HOSTS`, `OPERATOR_FACTORS`, `OPERATOR_TOTP_KEY`), its name, type and default are in `contract/settings.md`, the same for every backend. It reads the client address only through the trusted-proxy rule of ADR-0082, and start-up refuses the setting when no trusted proxy is configured and the process is not reached directly.
8. **The same serving rules** as ADR-0082: caching, fallback to the page for navigations, a real `404` for a missing file. The security headers are stricter: `Content-Security-Policy` with no third-party source and `frame-ancestors 'none'`, `X-Robots-Tag: noindex`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store` on every API answer.
9. **Rate limits** (ADR-0085) on the operator API: sign-in and second-factor attempts (ADR-0116); a limit per operator on operations and on exports, set high enough for normal work and low enough to stop a script (defaults: 60 operations and 10 exports per minute). They bound the damage of a stolen session.
10. **Start-up and shutdown** follow ADR-0080: the same schema check, its own health addresses.
11. **Development and tests.** `mise run dev` starts the backoffice on its own port, with the development server of `backoffice/` forwarding `/api/operator` to the backoffice process (one origin, as ADR-0018 asks). The end-to-end stack (ADR-0101) serves it on `https://backoffice.localhost` behind the same proxy: browsers resolve names under `localhost` to the machine itself. To confirm in the three browsers when the stack is extended; the fallback is the one ADR-0082 names, browsers running inside Docker.
12. **A project with no backoffice** does not start the second command; nothing else changes.

## The database role

| Option | Pros | Cons |
| --- | --- | --- |
| **The application's role, for both processes (chosen as the default)** | The two roles of ADR-0081 stay two; nothing to add to the Compose script, the grants and the tests of three backends | A compromised public process can read and write the operator tables and the runtime settings |
| A third role for the backoffice process; the application's role loses every right on the operator tables (`operators`, their credentials, factors and sessions) and the right to write `runtime_settings` | The public process cannot make an operator, open an operator session or flip a switch, even compromised. With the separate operator tables of ADR-0116 the protection is complete | A third password and grant list on every host, which ADR-0081 avoided; the worker needs the application's role only if no task touches the operator tables |

The default keeps ADR-0081 as it is. The stronger option became clean with the separate operator identity (ADR-0116): the operator tables are touched by the backoffice process and the command line only. It is priority P2, asked as BKO-Q13, and designed so that a project can turn it on without a code change: the role names are configuration, and the grants of the operator tables are in migrations of their own. The operator tables and `runtime_settings` are part of the contract schema, `contract/schema.sql`, with their default grants; each backend's own migration tool creates them (ADR-0121).

**Discussion.**

- **The built files.** The image build compiles `backoffice/` as it compiles `frontend/` (ADR-0082) and keeps the two outputs apart; each process serves only its own. Each backend's image holds both, so the same built backoffice is copied into each.
- **A proxy or a file host in front** stays possible, as for the web application: it must then apply rules 3, 5 and 8 itself and keep the operator API on the same address as the pages.
- **Hosts that bill per process.** The backoffice has a handful of operators and can run on the smallest size.
- **Desktop.** A desktop shell around the backoffice is not planned: it would change the origin and the cookie rules for no gain to a handful of operators. A browser is the client. If a desktop application comes later, it is a shell around the web application that uses the bearer transport (ADR-0137, the desktop application, proposed separately); the backoffice gets no such shell, since its API has no bearer transport.

**Depends on:** ADR-0018, ADR-0040, ADR-0074, ADR-0080, ADR-0081, ADR-0082, ADR-0085, ADR-0101 (end-to-end stack), ADR-0103, ADR-0113, ADR-0116, ADR-0121, ADR-0123, ADR-0124, ADR-0190.

## Sources

Checked on 2026-12-14.

- [OWASP ASVS 5.0.0](https://github.com/OWASP/ASVS/tree/v5.0.0/5.0/en): 3.5.4 (separate host names for separate applications), 3.5.1 and 3.5.3 (anti-forgery, Fetch Metadata), 8.4.2 (administrative interfaces: several layers, network location never the sole factor)
- [OWASP Cross-Site Request Forgery Prevention Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html) (Fetch Metadata as a primary defense for modern browsers, with Origin verification as fallback)
- [MDN, `Sec-Fetch-Site`](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Sec-Fetch-Site) (Baseline "widely available", in all browsers since March 2023); [caniuse](https://caniuse.com/mdn-http_headers_sec-fetch-site) (about 96.9% of global use)
- [OWASP Session Management Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html)
