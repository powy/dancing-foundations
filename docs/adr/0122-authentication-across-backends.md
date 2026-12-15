# ADR-0122: The same account authentication on every backend: one specification and one security suite, one implementation per language

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Authentication and organizations
- **Priority:** P1 (the most sensitive code of the foundation, and the most expensive to write three times)
- **Related:** completes ADR-0046, ADR-0072 and ADR-0073 (the authentication package, a Python package for FastAPI, SQLAlchemy and Alembic), which stay in force for the FastAPI backend. ADR-0072's sentence "no universal abstraction is built for a hypothetical change of framework" stays true: this record builds none. The implementations have their own records: ADR-0156 (Nest.js, `packages/auth-nest/`) and ADR-0176 (Rust, crate `auth`), both proposed separately. **Scope: accounts.** Operators of the backoffice are a separate identity with their own tables, sessions and sign-in: ADR-0116

**What is decided.** The authentication module is a Python package (ADR-0046) that "targets one supported stack" (ADR-0072). A Nest.js or Rust backend cannot install it. This record decides what "the same authentication" means for those backends: what is shared, what is written again, and how the guarantee of ADR-0046 (projects inherit verified behavior, and a fix reaches them as an update) is kept.

| Option | Pros | Cons |
| --- | --- | --- |
| **One specification (routes, tables, stored formats, rules), one black-box security suite, and one implementation per backend language, each a separately versioned module with the boundary of ADR-0072 (chosen)** | Every client and every row works with any backend; the sign-up still runs in the caller's transaction, with the personal organization and the queued email (ADR-0072); each implementation uses its language's maintained primitives; the Python package does not change; no external service | The sensitive logic exists three times; every authentication feature is paid three times; a flaw fixed in one must be looked for in the others |
| One authentication service for every backend (an identity server such as Ory Kratos, Keycloak, Zitadel or Rauthy; or the Python package run as its own process) | Written or adopted once: the only option that brings "written and reviewed once" back | A second process to deploy in every project, FastAPI ones included, against the zero-friction start of ADR-0017; the `/api/auth/…` contract, the account tables and the session model change for every backend and every frontend; the caller-owned transaction is lost: the account, its personal organization and its email can no longer commit together; a Rust or Nest.js project runs Python or Java. It reopens ADR-0017, and only the owner can weigh it |
| The authentication library of each ecosystem, with its own tables and routes (Better Auth, `axum-login`, Passport) | Least code | Three contracts and three schemas: the clients are no longer interchangeable, and the data model ADR-0017 set out to control is the library's. Each backend's record gives the detail (ADR-0156, ADR-0176) |
| One implementation in Rust, called from Python and Node through native bindings | The sensitive logic once | Most of the module is SQL in the caller's transaction and HTTP flows, done through each language's own driver and framework: the shared part would be small; a native build in every project; changes the FastAPI backend |

**Justification.** What ADR-0017 protects is the data model and the contract, and both can be shared without sharing code. What ADR-0046 protects is that behavior is verified and that a fix travels as an update: a suite that runs against every implementation gives the first, and a versioned module per language gives the second. The authentication routes are the part of the API every frontend calls first, and their behavior (the same answer for a known and an unknown address, single-use links, rotation, revocation) is contract, not implementation. The price is stated plainly below, because it is the largest cost of offering three backends.

**What is shared: the specification.** It is spread over the contract files of ADR-0120, written while the FastAPI backend builds sign-up and sign-in and then completes accounts (password reset, email change, rate limiting, the OIDC adapter):

1. **Routes.** Everything under `/api/auth/` in `contract/openapi.json`; and in `contract/behavior-cases.md`: the cookie's name and attributes, the CSRF contract (Origin check and the mandatory custom header on every unsafe cookie request) and the rule refusing a cookie together with a bearer token (ADR-0018), the bearer routes and lifetimes per transport (ADR-0107, mobile sessions, proposed separately), the public error codes, the neutral answers that hide whether an account exists.
2. **Tables.** Those of ADR-0072 (`accounts`, `sign_in_methods`, `credentials`, `sessions`, `auth_tokens`, `auth_factors`, `auth_events`, the rate-limit counters), in the schema snapshot (ADR-0121).
3. **Stored formats, to the byte**, in `contract/stored-formats.md`. They decide whether a row written by one implementation is read by another, and they are cheap to write down now:
   - a session or single-use token: 32 bytes from the system's secure generator, sent as base64url without padding, stored as its SHA-256 (the exact column type and encoding are fixed by the first migration and written there);
   - a password: a PHC string (`$argon2id$v=19$m=…,t=…,p=…$salt$hash`), verified with the parameters the string carries, hashed again at sign-in when they differ from the configured ones (ADR-0019); the parameters are explicit configuration with the same setting names and defaults in every backend, never a library's defaults (they differ between libraries);
   - the account email: one normalization rule, written as a list of steps with examples, applied before every comparison and storage;
   - identifiers: UUIDv7 (ADR-0084); instants with six fractional digits (ADR-0063);
   - the values of every status column, the shapes of JSONB documents, the audit and authentication event codes with their allowed fields (ADR-0077).
4. **Rate limiting** (ADR-0085): the table, the one atomic statement, the limits and their windows, and what is counted (per address, an IPv6 client by its /64) are shared rules. How the key is built is private to a backend and is not a stored format: a counter lives for one window and nothing else reads it. `contract/stored-formats.md` does not describe it, and no vector covers it.
5. **Rules with numbers.** Lifetimes per transport, rate limits and their windows, token lifetimes, what a sensitive change revokes.
6. **Test vectors.** `contract/auth-vectors.json`: passwords with PHC strings made by the reference, tokens with their stored hash, addresses with their normalized form. Each implementation has a unit test that reads the file. One more test per non-reference backend signs in an account created by the reference's seed.

**What is written again: the code.** Each implementation follows the rule of ADR-0017, "primitives never hand-written": Argon2, random values, OIDC validation and cookies come from maintained libraries of its language, chosen and justified in that backend's record. The CSRF check and the rate-limit statement are written in each module, because the libraries that exist implement another scheme or another table. Each is a separately versioned module (`packages/auth/` in Python, `packages/auth-nest/`, a crate `auth` in the Rust workspace) that the application uses through a public interface, never the reverse, with the three ports of ADR-0072 (email, sign-up data, rate-limit storage) and the caller-owned transaction: the module never commits and never sends an email itself. Hashing keeps the memory-budget semaphore and the benchmark command of ADR-0019. The proof by an isolated consumer project (ADR-0073) is required of an implementation before it leaves the repository, as for the Python package.

**The security suite is split in two.**

| Part | Where | Contents |
| --- | --- | --- |
| Black-box, run against every backend | `conformance/auth/` (ADR-0124), cases `CONF-AUTH-NNN` | Revocation and "sign out everywhere"; rotation at sign-in; idle and absolute expiry, with the lifetimes of `contract/conformance.env` set to seconds; CSRF on every unsafe cookie request, sign-in and sign-out included; a cookie with a bogus bearer header still checked; single-use tokens under concurrent use; the same answer for a known and an unknown account; rate limits across two processes; the OIDC refusals of ADR-0017 against the mock provider; the cookie's attributes; no token in any response but the one that issues it |
| Inside each implementation | That backend's own tests, cases `CASE-AUTH-NNN` of `contract/behavior-cases.md` | Comparable work for an unknown account (the dummy hash), as a guarantee, not as equal timings; a refused attempt does not call the hash function; the memory limit under a burst of sign-ins; commit before the response; a failing extension leaves no account, no organization and no queued email; no token in a log line or a span; the vectors of point 6 |

A backend is offered by the scaffold only when it passes the black-box part with no expired gap (ADR-0125). A security fix in one implementation opens an issue for each of the others, closed by a case in the shared suite when the flaw is observable through HTTP.

**Consequences, stated plainly.**

- **Every authentication feature costs three implementations.** The bearer routes for mobile (ADR-0107) and the OIDC adapter are each written three times; the operator sign-in of ADR-0116, which uses this module's primitives, also. In-house authentication was justified in ADR-0017 as "written and reviewed once for all projects"; with three backends that is no longer true. The other backends therefore start once the authentication contract is stable on FastAPI: once the example feature (`items`) exists and once the mobile session routes exist on FastAPI. Later additions reach them as declared gaps.
- **Emails.** The module decides the content of authentication emails (ADR-0072). The texts exist once, as `.po` catalogs in `contract/emails/`; each backend keeps its own layout template (ADR-0123).
- **Password hashes move.** A hash made by pwdlib is verified by the `argon2` crate (RustCrypto), by `@node-rs/argon2` and by the `argon2` npm package, since all read the PHC string. Node's built-in `crypto.argon2` returns raw bytes, not a PHC string, and is not used.
- **What a derived project can still do.** Plug an external provider beside the local issuer through the OIDC adapter (ADR-0017). A project that prefers its ecosystem's library takes it instead of the module, writes its own record, and leaves the shared contract for authentication.

**Operators are not in this record.** An operator of the backoffice is a separate identity (ADR-0116): own tables, own sessions, own sign-in under `/api/operator/auth`, a second factor always, never a bearer token. No "session audience" exists in any backend. What this module gives the operator sign-in is its primitives (password hashing with the semaphore, token generation and hashing) and a public module of pure second-factor functions; it still knows no application table. The protection of the TOTP secret and the recovery codes are in `contract/stored-formats.md` with vectors, written by ADR-0116's slices.

**What to do now, in the FastAPI project.** In the pull request that creates the authentication tables: write the stored formats and the normalization rule in `contract/stored-formats.md`, and commit the first vectors. With the security suite of ADR-0046, when accounts are completed: write the HTTP-observable security tests in `conformance/auth/`, not inside the package's own suite. Detail in the spec [CTR](../specs/CTR-backend-neutral-contract.md).

**Depends on:** ADR-0017, ADR-0018, ADR-0019, ADR-0046, ADR-0063, ADR-0072, ADR-0073, ADR-0077, ADR-0084, ADR-0085, ADR-0107, ADR-0116, ADR-0120, ADR-0121, ADR-0123, ADR-0124, ADR-0125.

## Sources

Checked on 2026-12-14.

- [OWASP Password Storage Cheat Sheet (argon2id; minimum m=19456, t=2, p=1)](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)
- [PHC string format](https://github.com/P-H-C/phc-string-format/blob/master/phc-sf-spec.md)
- [RustCrypto `argon2` 0.6.0: a PHC string is verified with the parameters it carries](https://docs.rs/argon2/latest/argon2/) and [its default parameters](https://docs.rs/argon2/latest/src/argon2/params.rs.html)
- [`argon2` for Node (0.45.3): PHC strings](https://github.com/ranisalt/node-argon2) and [@node-rs/argon2](https://github.com/napi-rs/node-rs/tree/main/packages/argon2)
- [Node.js `crypto.argon2` (added in 24.7.0; returns a buffer)](https://nodejs.org/api/crypto.html)
- [pwdlib 0.4.2](https://pypi.org/project/pwdlib/), [argon2-cffi](https://pypi.org/project/argon2-cffi/) and [its profiles (defaults: 64 MiB, 3 passes, 4 lanes)](https://raw.githubusercontent.com/hynek/argon2-cffi/main/src/argon2/profiles.py)
- [OWASP Cross-Site Request Forgery Prevention Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html)
- [OpenID Foundation conformance suite: one suite run against many implementations](https://gitlab.com/openid/conformance-suite/)
- [PostgreSQL 18 release notes (`uuidv7()`)](https://www.postgresql.org/docs/18/release-18.html), [Python `uuid.uuid7`](https://docs.python.org/3/library/uuid.html), [Rust `uuid` crate, `v7` feature](https://docs.rs/uuid/latest/uuid/)
- Not verified: the exact PHC output of `@node-rs/argon2` and its musl build (its PHC verification is stated on the package's page and was not confirmed by a test); whether Node's built-in Argon2 is formally stable; the current state of Ory Kratos, Keycloak, Zitadel and Rauthy (named as examples of the rejected option only).
