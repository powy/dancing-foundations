# ADR-0156: Authentication in the Nest.js backend: the in-house module rewritten as a versioned package, proven by the shared security suite

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Authentication and organizations
- **Related:** spec decisions NEST-D11, NEST-D18 to NEST-D21, NEST-D44. The TypeScript counterpart of ADR-0046 (packaging), ADR-0072 (boundary) and ADR-0073 (proof of reuse); implements ADR-0017 to ADR-0019, ADR-0070, ADR-0071, ADR-0085 and, once built on the reference, ADR-0107. The rules shared by every backend (one specification, stored formats to the byte, test vectors, one black-box security suite) are in ADR-0122; this record keeps what is specific to Nest.js. Operators are a separate identity (ADR-0116): their sign-in is not in this package

**What is decided.** The base has an in-house authentication module, shipped as a versioned Python package with its security test suite (ADR-0046). A Nest.js backend that must be interchangeable with the FastAPI one answers the same authentication routes with the same bodies, writes the same tables and gives the same guarantees. This record decides where that code comes from in TypeScript.

Facts below were read on 2026-12-14.

| Option | Pros | Cons |
| --- | --- | --- |
| **The same module rewritten in TypeScript as a versioned workspace package, `packages/auth-nest/`, following a written authentication contract and passing the same security suite, run over HTTP (chosen)** | The routes, tables and behaviors are the base's, so the web application, the mobile application and the backoffice work unchanged; the principle of ADR-0046 holds: a fix reaches every project as a dependency update; primitives still come from maintained libraries; one security suite proves every backend, so a guarantee cannot exist in one and be missing in another | The authentication code exists once per backend language: each fix is made in each package; the contract and the suite must be written language-neutral first: the work of ADR-0122, done during the base's first steps |
| Better Auth 1.7 | The most active authentication library for TypeScript: sessions in the database, organization, SSO, bearer and Expo plugins; Auth.js joined it in September 2025; backed by Vercel since July 2026 | Its own routes, bodies and tables (`user`, `session`, `account`, `verification`; names can be mapped, the model cannot): no separate credentials table, no "no account before verification" (ADR-0070); adopting it means a different authentication API for the Nest.js backend, so every frontend would need a second sign-in code path; ten security advisories between September and November 2026, two of them critical (a sign-in as another user through the OAuth state, a signing flaw in the Expo plugin); its NestJS integration is a community module that requires disabling the body parser, which conflicts with the raw body webhooks need |
| Auth.js (NextAuth) | Well known | In maintenance since it joined Better Auth: new projects are sent to Better Auth |
| Lucia, and its author's libraries (Oslo, Arctic) | Small, readable | Lucia is deprecated since March 2025; Arctic and most Oslo packages since 29 July 2026. The author's guidance is now to write sessions yourself from a written guide, which is the chosen option |
| Passport, with `@nestjs/passport` | What the NestJS documentation shows | Passport's last release is 0.7.0 from November 2023; it only standardizes how a request is authenticated: sessions, tokens, flows, tables and tests remain to be written, so it adds a dependency and removes no work |
| An identity server shared by all backends (Keycloak 26.8, Ory Kratos 26.2, Zitadel 4.22) | One implementation for every backend language; MFA and SSO included | One more critical service in development, CI and production, against the foundation's "no external service" (ADR-0017); it changes the base for every backend, and the account and session model the application needs stays to write; rejected by ADR-0017 for reasons that do not depend on the language |
| A hosted provider (Clerk, Auth0, WorkOS, Stytch) | No authentication code | Rejected by ADR-0017: an external account from the first clone; not re-examined here |

**Justification.** "Compatible" decides. The authentication routes are the part of the API every frontend calls first, and their behavior (same answer for a known and an unknown address, single-use links, rotation, revocation) is contract, not implementation. A library with its own API cannot be made to answer the base's contract without rewriting most of what it does, and it would bring its own tables beside the shared schema. The remaining question is only whether the rewrite is safe, and the answer is the one of ADR-0046: a package, a test suite, and primitives that are never hand-written.

## The package

1. **Place and name.** `packages/auth-nest/` (npm name `@app/auth-nest`, private, never published to the public registry), beside the Python `packages/auth/`. A member of the pnpm workspace (ADR-0102). It is compiled (JavaScript and type declarations in `dist/`), unlike the source packages of ADR-0104, because ADR-0073 requires the consumer to install the built package.
2. **Boundary: ADR-0072, unchanged.** It owns the same tables (`accounts`, `sign_in_methods`, `credentials`, `sessions`, `auth_tokens`, `auth_factors`, `auth_events`, the rate-limit counters) with its own migration series (ADR-0154). It never commits: every service function takes the caller's transaction handle (ADR-0153). It never sends an email: it calls the email port inside the transaction. It knows no business table.
3. **What it exports.** A NestJS module (`AuthModule.register({ ... })`) that the application mounts with the three ports of ADR-0072 (email, sign-up data as a zod schema, rate-limit storage) and the extension point (the transactional sign-up extension); the guards (`SessionGuard`, the CSRF check); the service functions the application and the command line call (block an account, revoke sessions, start a deletion); the schemas of its routes, so they appear in the application's OpenAPI document (ADR-0155). It also exports, for the operator sign-in of ADR-0116, its primitives (hash and verify a password under the memory semaphore, make and hash a token) and a module of pure second-factor functions (verify a TOTP code against a secret and a last step, build and verify WebAuthn challenges, make and check recovery codes). It knows no operator table: `platform/operators/` in the application owns them and calls these functions. Sessions have no audience.
4. **Primitives, never hand-written** (ADR-0017).

   | Need | Library | Why |
   | --- | --- | --- |
   | Password hashing, argon2id | `@node-rs/argon2` 2.2 | Reads and writes the standard PHC string, so hashes written by pwdlib verify here and the reverse; prebuilt binaries with no install script, which pnpm's default refusal of dependency build scripts accepts as is; runs off the event loop. `argon2` (node-argon2 0.45) is the equivalent alternative, with an install script. Node's own `crypto.argon2` (since 24.7) returns raw bytes with no PHC encoding and no verify function: using it would mean hand-writing the format, so it waits |
   | Random tokens, hashes, constant-time comparison, HMAC | `node:crypto` | The standard library, as Python's `secrets` and `hmac` |
   | OIDC client | `openid-client` 6.9 | OpenID-certified relying party library, one maintainer of long standing (also the author of `jose`); the role of Authlib in ADR-0017. Tested against the same mock provider container |
   | Second factor of operators (ADR-0116) | otplib (TOTP), `@simplewebauthn/server` (passkeys) | The Node libraries ADR-0116 lists (otplib 13.6, `@simplewebauthn/server` 14.2, both MIT). Not re-verified for this record; confirmed when that slice is built |
5. **Same parameters, same stored formats** (spec, NEST-D44). Argon2 parameters are explicit configuration with the same names and defaults as the FastAPI backend; session and link tokens are 256 bits, stored as SHA-256. The rate-limit key is private to this package: it is not a stored format and has no vector. The formats are written to the byte in `contract/stored-formats.md` and proven by the vectors of `contract/auth-vectors.json`, which this package's tests read (ADR-0122). A database written by one backend is therefore readable by the other for everything durable. It costs nothing when decided now. Changing backend on a database that has data stays possible for the contract schema, but is not a supported or tested feature (ADR-0121).
6. **Hashing budget.** `@node-rs/argon2` computes on Node's worker pool (four threads by default), which file and DNS operations share. The package keeps the semaphore of ADR-0019, sized from the declared memory budget, and the pool size (`UV_THREADPOOL_SIZE`) is set in the entry point above that number, so hashing cannot starve the rest. The benchmark command of ADR-0019 exists here too.
7. **CSRF: the contract of ADR-0018, written in the package.** An Origin check and the mandatory custom header on every unsafe cookie request, sign-in and sign-out included; about thirty lines, tested by the security suite. Token libraries (`csrf-csrf`, `csurf`, deprecated) implement another scheme and would change what the frontends send.
8. **Rate limiting: the statement of ADR-0085, in the package.** One atomic `INSERT … ON CONFLICT … DO UPDATE … RETURNING` on the package's counter table, in its own short transaction, behind the storage port. `@nestjs/throttler` has no PostgreSQL storage and counts in memory by default, per process; `rate-limiter-flexible` supports PostgreSQL but with its own table and window model, so the shared schema and the documented boundary behavior would differ.

## Proving it

9. **The security suite is shared and black-box.** The cases of ADR-0046 (revocation, rotation, absolute and idle expiry, CSRF on sign-in and sign-out, a single-use link under concurrency, equal answers for known and unknown accounts, a cookie request with a bogus bearer header, the OIDC refusals of ADR-0017) are requests and expected answers. They are written once, over HTTP, in `conformance/auth/` (ADR-0124), as `CONF-` cases, and run against each backend's production image and its consumer application. Expiry cases use the lifetimes of `contract/conformance.env`, set to seconds.
10. **What HTTP cannot see is tested inside the package**, and listed in `contract/behavior-cases.md` as `CASE-` cases so no backend skips one; each test here carries the identifier as the prefix of its name: an unknown account still costs a dummy hash; a refused attempt does not call the hash function; the count survives a refusal; a burst of sign-ins stays under the memory budget; no token appears in a log line or a span.
11. **Consumer test (ADR-0073).** `packages/auth-nest/consumer-test/`: a minimal NestJS application outside the workspace (its own lockfile, `--ignore-workspace`), installing the tarball `pnpm pack` produced. Same scenarios as the Python one: install, migrate, sign up, sign in, reset; the three ports and one extra sign-up field; a failing extension leaves nothing behind; upgrade from the previous released version with existing data.
12. **Versioning and extraction.** SemVer and a changelog; security fixes as patch versions. The package moves to its own repository, installed from a git tag, before a second project uses it (ADR-0046).

**Discussion.**

- **The cost stated plainly.** The foundation would hold the same authentication logic in two languages, three with Rust. A security fix is a change in each. This is the price of "a project picks one backend"; the shared suite is what keeps the copies honest, and a derived project carries only one of them.
- **Why not make the Python package the only implementation, called as a service.** One implementation, but a Python service in every Nest.js project and a network hop on every request: the external identity server option again, with our own code.
- **What a derived project can still do.** Plug an external provider beside the local issuer through the OIDC adapter, exactly as ADR-0017 says. A project that wants Better Auth's wider feature set and accepts its API takes it instead of this package and writes its own record; it then leaves the shared contract for authentication.
- **Order of work.** The contract and the suite come first and are written against the FastAPI package, which already exists; the TypeScript package is then built until the suite passes. The mobile additions (ADR-0107) and the second-factor functions used by operators (ADR-0116) follow the base, never precede it; until then they are dated gaps (ADR-0125).
- **The mobile additions in this package** (spec, NEST-S8): bearer issuance on a sibling route, off by default; the bearer transport on every authenticated route, with cookie and bearer together refused; lifetimes per transport; the CSRF rule for a request with no `Origin` and no cookie; the nullable column `sessions.client_name`; the second ending of the OIDC callback with a single-use code and PKCE, and its exchange route. The operator API never accepts the bearer transport.

**Depends on:** ADR-0017, ADR-0018, ADR-0019, ADR-0046, ADR-0070, ADR-0071, ADR-0072, ADR-0073, ADR-0085, ADR-0102, ADR-0107, ADR-0116, ADR-0120, ADR-0121, ADR-0122, ADR-0124, ADR-0125, ADR-0153, ADR-0154, ADR-0155.

## Sources

- [Better Auth, database concepts (required tables, mapping)](https://better-auth.com/docs/concepts/database)
- [Better Auth, security advisories](https://github.com/better-auth/better-auth/security/advisories)
- [Better Auth joins Vercel (7 July 2026)](https://better-auth.com/blog/better-auth-joins-vercel)
- [Auth.js joins Better Auth](https://better-auth.com/blog/authjs-joins-better-auth)
- [Better Auth, NestJS integration (community module, body parser)](https://better-auth.com/docs/integrations/nestjs)
- [Lucia (deprecated, guidance)](https://lucia-auth.com/) and [deprecation of Arctic and Oslo (29 July 2026)](https://pilcrowonpaper.com/blog/18)
- [Passport, commit history](https://github.com/jaredhanson/passport/commits/master)
- [openid-client](https://github.com/panva/openid-client)
- [@node-rs/argon2](https://github.com/napi-rs/node-rs/tree/main/packages/argon2) and [node-argon2](https://github.com/ranisalt/node-argon2)
- [Node.js, `crypto.argon2` (raw output)](https://nodejs.org/docs/latest-v24.x/api/crypto.html)
- [argon2-cffi, parameters and PHC format](https://argon2-cffi.readthedocs.io/en/stable/api.html)
- [OWASP, Password Storage Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)
- [OWASP, Cross-Site Request Forgery Prevention Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html)
- [@nestjs/throttler (storages)](https://github.com/nestjs/throttler)
- [rate-limiter-flexible](https://github.com/animir/node-rate-limiter-flexible)
- [pnpm, supply chain security (build scripts)](https://pnpm.io/supply-chain-security)
- [Keycloak releases](https://github.com/keycloak/keycloak/releases)

## Consolidation notes

- The shared rules (one specification, stored formats, vectors, one security suite) are in ADR-0122; this record keeps the Nest.js package and its libraries (R20). References to ADR-0150 and ADR-0160 now point to ADR-0120, ADR-0122, ADR-0124 and ADR-0125.
- Operators are a separate identity (R14): the "admission check of ADR-0116" extension point and the "audience on sessions" are removed. The package instead exports its primitives and pure second-factor functions; the operator tables and sign-in live in the application (`platform/operators/`). The second-factor libraries are the ones ADR-0116 lists.
- File names: stored formats in `contract/stored-formats.md` with `contract/auth-vectors.json`; proof obligations are `CASE-` cases of `contract/behavior-cases.md`; the HTTP suite is `conformance/auth/`; test lifetimes in `contract/conformance.env` (R1, R3, R4).
- Changing backend on live data is possible, not a supported feature (R7).
- The mobile additions this package carries are listed (R17).
- Left as written, to settle: point 5 keeps "the rate-limit key is the same HMAC" (R1 lists the rate-limit key among the stored formats), while R24 calls the rate-limit key private to a backend. Reported to the coordinator; the spec's NEST-R5 follows R1 for now.
- The choice (an in-house package, `@node-rs/argon2`, `openid-client`) is unchanged.
- final check: point 5 no longer says the rate-limit key is the same HMAC; the key is private to a backend, R31.
