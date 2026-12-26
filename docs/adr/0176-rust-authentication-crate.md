# ADR-0176: Authentication in Rust: a versioned workspace crate that reimplements the package's contract, proven by the shared security suite

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Authentication and organizations
- **Related:** spec decision RUST-D7. The Rust counterpart of ADR-0017, ADR-0018, ADR-0019, ADR-0046, ADR-0070 to ADR-0073 and ADR-0085; it also implements the proposed ADR-0107 (bearer sessions) when it is accepted. The shared rules (one specification, stored formats to the byte, test vectors, one black-box security suite) are ADR-0122; this record is how the Rust backend meets them. ADR-0122 covers accounts; operators are a separate identity (ADR-0116), outside this crate except for the primitives it exposes

**What is decided.** The base writes authentication in-house, as a versioned Python package with its own security test suite (ADR-0046), because no maintained library fits and a provider would break "clone, run, get a working account" (ADR-0017). This record decides what the Rust backend does for the same contract: the same routes under `/api/auth/…`, the same tables, the same guarantees.

| Option | Pros | Cons |
| --- | --- | --- |
| **A crate of the workspace, `auth`, that reimplements the contract with maintained primitives; its own version, migrations and tests; proven by the same HTTP security suite as the reference (chosen)** | The same routes, tables and guarantees, so every frontend and the rows written by the other backend work unchanged (ADR-0122, ADR-0125); the boundary of ADR-0072 maps well onto Rust (see below); no external service | A second implementation of the most sensitive code in the foundation, to write, review and keep in step; it is the largest single part of the port |
| `axum-login` (0.19.0) on `tower-sessions` (0.15.0) | Maintained; a session layer and a login abstraction ready to use | It brings its own session record and store, where the contract fixes the `sessions` table, the token hashing, the transport and assurance level columns, and a CSRF rule; none of sign-up, verification, reset, linking, re-authentication or OIDC is in it. What it would save is the smallest part |
| A Rust authentication framework (`better-auth` for Rust 0.10.0, 1.0 in alpha; `authkit` 0.1.0) | Batteries | Young; its README warns that APIs and schemas can change; its own schema and SeaORM; not the reference's contract |
| An identity server shared by every backend (Keycloak, Ory Kratos, Zitadel, Rauthy) | Authentication written by none of the backends, so written once for the three | An external service from the first clone, which ADR-0017 refused for the base; the `/api/auth/…` contract, the account tables and the session model would all change, for every backend and every frontend. This is a different foundation, not a Rust decision |
| The reference's Python package run as a small service beside the Rust backend, which only validates sessions by reading the shared table | One implementation of the flows; the Rust side writes one query | A Python process in a project that picked Rust; two deployables, two languages to patch; the transactional extension points of ADR-0072 (create the personal organization in the sign-up transaction) cannot cross a process boundary |

**Justification.** Backends are interchangeable, which makes the authentication routes part of the contract, so the Rust backend must serve them itself. No Rust library provides them (verified 2026-12-14: there is no mature in-process equivalent of Django's authentication), which is the position the base was in with Python. The base's answer applies unchanged: assemble maintained primitives, and make the result a versioned crate with a security suite.

**The multi-backend cost, stated plainly.** In-house authentication was justified in ADR-0017 as "written and reviewed once for all projects". With three backends it is written three times. The shared identity server is the option that would bring it back to once, at the price of ADR-0017's first requirement. This record does not reopen ADR-0017; the question is put to the owner (spec question RUST-Q5, and ADR-0122), because only the owner can weigh it.

## Primitives, never hand-written

| Need | Crate (version, last release) | Note |
| --- | --- | --- |
| Password hashing | `argon2` 0.6.0 (August 2026), RustCrypto, with `password-hash` 0.6.1 | PHC strings, the format pwdlib writes |
| Random tokens | The operating system's generator through `rand` 0.10.5 (`SysRng`) | 256 bits, as ADR-0018 |
| Hashing and keyed hashing | `sha2` 0.11.3, `hmac` 0.13.0 | Session and token hashes; rate-limit key fingerprints |
| Constant-time comparison | `subtle` 2.6.1 (stable, no release since 2024) or `constant_time_eq` 0.6.2 | Chosen at build; both are small |
| Cookies | `cookie` 0.18.4 through `axum-extra` 0.12.6 | |
| OIDC client | `openidconnect` 4.1.0 (October 2026) | Discovery, PKCE, nonce, ID token validation; built on `oauth2` 5.0.0 |
| Second factor of operators (ADR-0116) | `totp-rs` 6.0 (MIT) for authenticator codes; `webauthn-rs` 0.6 (MPL-2.0, still before 1.0) for passkeys | Versions and licenses as checked for ADR-0116, not re-checked for this record. MPL-2.0 is on ADR-0094's list. Used through a module of pure functions (rule 10), never by account routes |

`password-auth` (2.0.0) wraps Argon2 with fixed defaults; it is not used because ADR-0019 wants explicit parameters from configuration.

## Rules

1. **Passwords are portable between backends.** The stored formats are those of `contract/stored-formats.md`, proven by the vectors of `contract/auth-vectors.json` (ADR-0122). The Argon2id parameters come from the same settings as the reference (ADR-0019: explicit, never a library's defaults; the Rust crate's defaults differ from argon2-cffi's, which is one more reason). Verification reads the parameters from the stored PHC string, so a hash written by pwdlib verifies in Rust and the reverse; a test signs in through the Rust backend with an account created by the reference's seed. Verify-and-update, the dummy hash for an unknown account, and "never truncated" are kept.
2. **Hashing never blocks the runtime.** It runs in `spawn_blocking`, behind a Tokio semaphore whose size is derived from the declared memory budget, and after the rate limiter (ADR-0019, ADR-0085). The hash cost is measured by the Argon2 benchmark command, which is part of the required set of `contract/commands.md` (R10); its name is the one that file gives, the same in every backend.
3. **Sessions follow ADR-0018 to the letter:** the token's length and encoding, SHA-256 stored in the same column in the same encoding, the `transport` and `aal` columns (there is no `audience` column: operator sessions are a separate table, ADR-0116), the nullable `client_name` column of ADR-0107, absolute and idle expiry per transport, bounded `last_seen` updates, rotation, the cookie's name and flags from configuration with the production refusal at start-up. A request carrying both a cookie and a bearer token is refused.
4. **CSRF is a small layer of our own** (Origin check and the mandatory custom header), about fifty lines: the available CSRF crates implement token schemes the contract does not use.
5. **The caller owns the transaction, and the compiler checks it.** Every service function of the crate takes `&mut PgConnection`: it can run statements on the caller's transaction and has no way to commit it, since it never receives the transaction object. ADR-0072's rule "the package never commits" is a convention in Python and a type in Rust. The crate's routes open the application's unit-of-work block, which they receive when mounted, and it commits before the response is built (ADR-0172).
6. **Ports are traits** the application implements when it mounts the crate (ADR-0072): `EmailPort` (write the outbox row in the given transaction), `SignUpExtension` (the typed extra sign-up fields and the transactional hook; a refusal is an outcome, a failure an error, ADR-0179), `RateLimitStore` (the PostgreSQL implementation ships with the crate). There is no admission check port: with operators as a separate identity, nothing decides which session may enter which assembly.
7. **The crate depends on no other crate of the workspace** (ADR-0178). Its migrations are its own series (ADR-0173). It provides `auth::router(…)`, which the application mounts; it knows nothing of organizations or profiles.
8. **Rate limiting is ADR-0085 unchanged:** one table, one atomic `INSERT … ON CONFLICT … DO UPDATE … RETURNING`, the database's clock, a short transaction committed before the work, `503` when the store fails. `governor` and `tower_governor` count in the memory of one process, which ADR-0085 already rejected.
9. **OIDC is ADR-0017's contract unchanged:** `response_mode=query`, `state`, `nonce` and the PKCE verifier in a short-lived server-side record, every negative case tested, against the same mock provider container.
10. **What the crate exposes for the operator sign-in (ADR-0116).** Operators are not accounts, and their tables, routes and sessions are not in this crate: they belong to the application's crate `platform/operators` (ADR-0178). The crate only makes public what that module needs, as the Python package does: hash and verify a password behind the memory semaphore, make and hash a token, and a module `second_factor` of pure functions (verify a TOTP code against a secret and a last accepted step; build and verify WebAuthn challenges; make and check recovery codes). The crate still knows no application table. The protection of the TOTP secret and the recovery codes follow `contract/stored-formats.md`, with vectors.
11. **The rate-limit key** is private to this crate: it is not in `contract/stored-formats.md` and has no vector, because counters are short-lived. Only the table, the statement, the limits and what is counted are shared.

## Packaging and proof (ADR-0046, ADR-0073)

- **Version.** The crate has its own SemVer version and changelog. It is a path dependency inside the foundation and moves to its own repository, consumed by a git tag, before a second project uses it, as the base's package does. How well Renovate proposes updates of a Cargo dependency pinned by git tag was not verified; if it is poor, the crate is published to a private registry instead.
- **Its security suite is in two parts,** following ADR-0122 and ADR-0124: the cases a black-box test can state run in the shared conformance suite (`conformance/auth/`, identifiers `CONF-AUTH-NNN`), against the Rust backend as against the reference; the others (comparable work for an unknown account with the dummy hash, a refused attempt that does not call the hash, the memory limit under a burst, no token in a log or a span) are the crate's own tests, each carrying its case identifier (`CASE-AUTH-NNN`, as the module `case_auth_nnn`, ADR-0180).
- **Consumer test.** A minimal Axum application outside the workspace (its own `[workspace]` table, so Cargo cannot resolve anything from the parent) depends on the crate as packaged by `cargo package`, not on the source folder; it implements the ports, adds one sign-up field and a personal-organization hook with a foreign key to `accounts`. Scenarios as ADR-0073: migrations, sign-up, sign-in, reset, a failing hook leaves nothing, upgrade from the previous release with existing data.

## Where exact parity is costly

| Point | Recommendation |
| --- | --- |
| Timing equality for unknown accounts (dummy hash) | Parity of the guarantee (comparable work), not of the timings; a named case, measured loosely |
| The text of authentication emails | Parity of the texts: they come from the shared `.po` catalogs of `contract/emails/` (RUST-D14). The layout is the Rust backend's own. The suite checks recipient, language, subject and the exact link form |
| ADR-0107's bearer routes and the other mobile additions | Built in the Rust crate after the reference, in spec slice S8, each as a declared gap until then (ADR-0125) |
| The operator sign-in of ADR-0116 | Not in this crate: built in `platform/operators` in spec slice S9, on the functions of rule 10 |
| Error codes of validation on the auth routes | Parity of codes; how many are listed follows the contract (at least one for a shape error, all for constraint violations, RUST-D12) |

**Depends on:** ADR-0017, ADR-0018, ADR-0019, ADR-0046, ADR-0070, ADR-0071, ADR-0072, ADR-0073, ADR-0085, ADR-0107, ADR-0116, ADR-0122, ADR-0124, ADR-0125, ADR-0172, ADR-0173, ADR-0178, ADR-0179.

## Sources

- [argon2 (RustCrypto)](https://docs.rs/argon2/latest/argon2/) and [its default parameters](https://docs.rs/argon2/latest/src/argon2/params.rs.html)
- [pwdlib, Argon2 hasher](https://raw.githubusercontent.com/frankie567/pwdlib/main/pwdlib/hashers/argon2.py) and [argon2-cffi profiles](https://raw.githubusercontent.com/hynek/argon2-cffi/main/src/argon2/profiles.py) (defaults: 64 MiB, 3 passes, 4 lanes)
- [PHC string format](https://github.com/P-H-C/phc-string-format/blob/master/phc-sf-spec.md)
- [OWASP Password Storage Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)
- [openidconnect](https://crates.io/crates/openidconnect) (4.1.0)
- [axum-login](https://crates.io/crates/axum-login) and [tower-sessions](https://crates.io/crates/tower-sessions)
- [better-auth for Rust (stability warning)](https://github.com/better-auth-rs/better-auth-rs)
- [Rauthy](https://github.com/sebadob/rauthy)
- [rand 0.10, generators](https://docs.rs/rand/latest/rand/rngs/index.html)
- [governor](https://docs.rs/governor/latest/governor/)
- [OWASP Session Management Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html)
- [totp-rs](https://crates.io/crates/totp-rs), [webauthn-rs](https://crates.io/crates/webauthn-rs) (versions and licenses as read for ADR-0116)

## Consolidation notes

Changed on 2026-12-14 to follow the rulings of `RECONCILIATION.md`, a file that is not in the repository.

- **R20:** the shared rules of authentication across backends are ADR-0122; this record keeps what is specific to Rust and points to it. ADR-0170 became ADR-0125 and ADR-0175 became ADR-0124.
- **R14:** operators are a separate identity. Removed: the `audience` column of sessions, the admission check port, "ADR-0116's second factor built in the crate". Added: rule 10 (the primitives and the pure second-factor functions the crate exposes to `platform/operators`) and the libraries `totp-rs` and `webauthn-rs`.
- **R1, R7:** stored formats and vectors are `contract/stored-formats.md` and `contract/auth-vectors.json`.
- **R4:** case identifiers `CONF-AUTH-NNN` and `CASE-AUTH-NNN`.
- **R9:** shared catalogs, own layout templates.
- **R8:** validation follows the contract; it is no longer a difference.
- **R17:** `sessions.client_name` and lifetimes per transport named in rule 3.
- **Not settled by the rulings:** the rate-limit key is a stored format in R1 and a private opaque value in R24 (rule 11).
- final check: rule 11 settled, the rate-limit key is private, R31.
- final check: expiry and the single-use token under concurrency are black-box cases of `conformance/auth/`, as ADR-0122 and ADR-0156 say; the crate's own list now matches ADR-0156 rule 10, R3.
- section H of that file: rule 2 no longer invents a name for the benchmark command; it is the Argon2 benchmark of the required set, named in `contract/commands.md`, H10 and R10.
