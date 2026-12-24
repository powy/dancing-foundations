# ADR-0116: Operator identity: operators are a separate identity, with their own sessions and a second factor always

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Authentication and organizations
- **Priority:** P1 (the tables, the sign-in contract of three backends and the audit actor all follow from it)
- **Related:** spec decisions BKO-D4, BKO-D18, BKO-D19; open question BKO-Q4. When accepted, it changes ADR-0085 (limits for operator sign-in) and ADR-0072 (the authentication package exposes its primitives and a second-factor module); their status lines then say so. It does not change ADR-0017, ADR-0018, ADR-0079 or C08. Scope: this record covers operators; ADR-0122 (authentication across backends) covers accounts only

**What is decided.** Who an operator is for the backoffice, how they sign in, and how that access is given and taken away. ADR-0074 required "a platform administrator role distinct from organization roles, with audited access"; the glossary already names the person an *operator*.

| Option | Pros | Cons |
| --- | --- | --- |
| **Operators are a separate identity (chosen).** Tables of their own (`operators`, their credentials, factors, sessions and invitations), a sign-in of their own under `/api/operator/auth`, built from the same primitives as the account sign-in. An operator is never an account | Isolation by construction: no session, password, recovery path or rate-limit counter is shared with the public side, so no rule is needed to keep them apart; the public sign-in, its sessions and its deletion rules do not change at all; staff and customers have different lifecycles (an operator leaves the company; an account deletes itself) and each keeps its own; company single sign-on fits naturally later; a third database role can close the tables to the public process (ADR-0114); the contract each backend implements is small and stands alone | A second sign-in path to write and keep safe in each backend, though a small one (no sign-up, no recovery by email, no linking); a person who is also a customer has two identities |
| An operator is an account holding an operator grant; the `sessions` table gains an audience (the main alternative, described in full in the discussion) | One sign-in implementation; one identity per person | Some ten rules exist only to keep the two sides apart (what a public password reset does to backoffice sessions, who may change a factor, operators exempt from deletion and from the inactivity purge, limits per audience, the list of sessions shown to the account), each to implement and test in three backends; it changes ADR-0017, ADR-0018, ADR-0079 and C08; a weakness of the public sign-in is one mistake away from the backoffice |
| Identity delegated to a company identity provider only (OIDC single sign-on), no local operator sign-in | The practice of larger companies: one place for staff identity, offboarding and phishing-resistant factors | An external account is required to run the backoffice, against the foundation's "no external account"; a solo founder has no identity provider. Kept as a designed addition (rule 15) |
| A flag on the account (`is_operator`, the Django `is_staff` pattern) | One column | Access with no history; an authorization concept stored in the identity table, which ADR-0072 keeps free of application roles; no separation at all |

**Justification.** Keeping workforce identity apart from customer identity is the common practice once a product has staff: the two populations differ in who creates them, how they recover access, which factors are mandatory, how long a session lives and what happens when they leave. The model with one identity (an account holding an operator grant, sessions with an audience) pays for it with a list of rules whose only purpose is to rebuild that separation, and it still has to recommend that an operator use a dedicated account. With three backends, each of those rules would be implemented and tested three times. Separate tables give the same result by construction, leave the accepted authentication records untouched (an accepted record does not change unless forced), and cost a sign-in path that is small because it has none of the hard parts of the public one: nobody signs up, nobody recovers by email, nothing is linked.

The honest cost is a second authentication code path. It is kept small and safe by three things: it reuses the primitives already reviewed (password hashing of ADR-0019, token generation and hashing of ADR-0018, the rate limiter of ADR-0085); its behavior is a written HTTP contract, checked by the conformance suite on every backend; and its negative cases are a security test list of their own (the test plan of the [BKO spec](../specs/BKO-backoffice.md)).

## The operator

1. **Tables of the application** (`platform/operators/` in the FastAPI backend; the same tables in every backend: they are part of the contract schema, `contract/schema.sql`, and each backend's own migration tool creates them, ADR-0121):
   - `operators`: identifier, email (unique), display name, operator role (ADR-0117), status (`invited`, `active`, `suspended`), language, who invited them, dates, a version for `If-Match`.
   - `operator_credentials`: the password hash, in a table of its own so that no read of an operator ever loads it (as ADR-0017 does for accounts).
   - `operator_factors`: type (`totp`, `passkey`), the factor's data, the last accepted time step for TOTP; and the hashed recovery codes.
   - `operator_sessions`: token hash, operator, creation, last activity, expiry, the factor used, the instant of the last fresh proof.
   - `operator_invitations`: hashed invitation token and hashed enrollment code, expiry.
   Each has its entry in the retention registry (ADR-0079): sessions purged at expiry, invitations after 7 days, a suspended operator's row kept 12 months (the audit log refers to it), then anonymized.
2. **The first operator comes from the command line** (`operators create --email ... --role lead`), run through the host's facility (ADR-0074). It prints the enrollment code once. This command and the one that resets an operator's access are in the required set every backend has; their exact names, arguments and output are fixed in `contract/commands.md`. Afterwards the backoffice invites, for the role holding that capability.
3. **Nobody changes their own access.** In the backoffice an operator cannot change their own role, suspend or reactivate themselves, or reset their own factor through the operator-management operations.
4. **A product always keeps one `lead`.** The last active `lead` cannot be suspended or demoted; the check and the change happen in one transaction that locks the rows, as the last-owner rule of an organization does (ADR-0069).
5. **Checked at every request.** The operator's status and role are read again on each request. Suspending an operator, or changing their role, deletes their sessions in the same transaction.
6. **No link to an account.** An operator's email may also be an account's email; nothing follows from it. Operators do not appear in account search, are not subject to account deletion or the inactivity purge, and are told in their invitation what is recorded about them.

## Sign-in and session

7. **Invitation.** An invitation, and a factor reset, send the operator an email with a single-use link (24 hours) and show the inviter a single-use enrollment code, once, to hand over by another channel. Accepting requires both: the link alone, read in a compromised mailbox, enrolls nothing. Accepting sets the password and enrolls the first factor before any session exists.
8. **Sign-in is two steps.** Email and password, then the second factor. Between the two the server holds a pending sign-in (five minutes) that is not a session and gives access to nothing. A wrong email, a wrong password and a suspended operator receive the same answer.
9. **No self-service recovery.** No password reset by email, no factor reset by email. A `lead`, or the command line, resets: the operator's sessions are deleted, the credentials and factors are discarded, and a new invitation starts (rule 7). A signed-in operator can change their own password and manage their own factors after a fresh proof.
10. **The session** is a row of `operator_sessions`, carried by the cookie of ADR-0114 only: there is no bearer token for the operator API, and the bearer transport that ADR-0107 (mobile sessions, proposed separately) adds for the mobile application is never accepted on it. Idle expiry 30 minutes, absolute lifetime 12 hours, both configurable downwards; the last activity is written at most one minute late. NIST SP 800-63B-4 gives, for its second assurance level, at most 1 hour of inactivity and 24 hours overall, and for the third 15 minutes and 12 hours: the defaults sit between the two.
11. **Fresh proof for sensitive operations.** Operations marked sensitive (ADR-0117) require a second-factor proof less than five minutes old, given at `/api/operator/auth/step-up`. Without it the API answers `403` with the code `step_up_required`, and the interface asks for the factor and retries.
12. **Attempts are limited** (ADR-0085), under keys of their own: five wrong passwords, or five wrong codes, for an operator within fifteen minutes refuse further attempts for the rest of the window, at sign-in and at a fresh proof, counted before the answer; a limit per network address covers unknown emails. A TOTP code is accepted once: the last accepted time step is stored. One step of clock drift is tolerated each way.
13. **Stored carefully.** A TOTP secret is encrypted with a key from the environment, with its key identifier beside it so the key can be rotated; the backoffice process refuses to start when the key is missing (ADR-0080). Ten recovery codes, shown once, stored hashed, each single-use. Both stored formats are contract, written to the byte in `contract/stored-formats.md` (the encryption of the TOTP secret and its key identifier; the encoding and hashing of a recovery code), with test vectors in `contract/auth-vectors.json`: an operator enrolled under one backend can sign in under another.
14. **Recorded.** Operator sign-ins, failures for a known operator, lockouts, factor changes and resets are written to `audit_events` under `access.operator.*` and `ops.operator.*` codes (ADR-0117). A new sign-in sends the operator an email naming the time and the browser.
15. **Company single sign-on: designed, not built.** A project with an identity provider adds OIDC sign-in for operators: `operators` gains the issuer and subject, the adapter of ADR-0017 is reused with a redirect address of its own, and the local password is turned off by configuration. The second factor stays required here unless the provider's token proves it (`amr`, `acr` and `auth_time` checked, as ASVS 6.8.4 asks). An operator is still created by invitation: signing in at the provider never creates one.

## Which second factor

| Option | Pros | Cons |
| --- | --- | --- |
| **Both, in the scaffold: authenticator codes (TOTP) with recovery codes first, passkeys (WebAuthn) in the next slice; passkeys recommended to operators, and a setting to refuse TOTP (chosen)** | TOTP works on any machine with no hardware, so a clone signs in at once; passkeys give the phishing-resistant factor that NIST asks every AAL2 service to offer and that CISA urges for administrators; a project that wants only passkeys sets `OPERATOR_FACTORS=passkey` | Two factor types to implement and test in each backend |
| TOTP only | The smallest build | A code can be phished by a look-alike page or read out on the phone: the Twitter investigation concluded that hardware keys "would have stopped" its attackers |
| Passkeys only | The strongest; nothing typed | A developer on a machine with no authenticator cannot sign in to a fresh clone; a passkey is bound to the address, so each environment has its own enrollment; a lost device needs another way in anyway |

TOTP is the floor ASVS asks (6.3.3, level 2: a second factor; level 3: a hardware-based, phishing-resistant one). Passkeys are no longer hard to test: since Playwright 1.61 a virtual authenticator works in every browser the end-to-end tests use, where it used to work in one browser engine only, which was the reason to delay passkeys. The libraries exist in the three languages:

| | TOTP | Passkeys |
| --- | --- | --- |
| Python | pyotp 2.12 (MIT) | `webauthn` 3.0 (py_webauthn, BSD-3-Clause) |
| Node | otplib 13.6 (MIT) | `@simplewebauthn/server` 14.2 (MIT) |
| Rust | totp-rs 6.0 (MIT) | webauthn-rs 0.6 (MPL-2.0, still before 1.0) |
| Browser | | `@simplewebauthn/browser` 14.2 (MIT) |

The licenses above are on ADR-0094's list (MPL-2.0 included). Whatever else these libraries bring in a backend's dependency tree is added to that list with the backend's first lockfile, as a dated amendment.

## In each backend

Operator sign-in is a small module of its own beside the authentication module, in every backend: it uses that module's primitives (password hashing, token generation and hashing) and pure second-factor functions. The authentication modules are `packages/auth/` (Python), `packages/auth-nest/` and the crate `auth` of the Rust workspace. No backend has a "session audience". What follows describes the FastAPI backend; the other two do the same in their own layout.

The authentication package (ADR-0046) stays the home of authentication code. It gains a public module of pure second-factor functions (verify a TOTP code against a secret and a last step; build and verify WebAuthn challenges; make and check recovery codes) and exposes the primitives it already has (hash and verify a password with the memory semaphore, make and hash a token). It still knows no application table: `platform/operators/` owns the tables and calls the functions. The same module lets a project offer a second factor to its accounts later, with the unused `auth_factors` table of ADR-0017; that offering is the project's record.

## Discussion

- **What this protects against, stated precisely.** A stolen or reset account password, a script injected into the public application, an operator whose access was withdrawn, and a mailbox read by someone else. It does not protect against a compromise of the public process when that process uses the same database role; the third role of ADR-0114 answers that.
- **Tests need an operator.** Under the settings of `contract/conformance.env`, every backend accepts a fixed TOTP secret for the operator the suite creates with `operators create`; in development the seed command creates an operator with the same fixed secret. A start-up check refuses this setting in production (ADR-0080). In development and under the conformance settings only, `operators totp-code` prints the current code, so nobody needs a phone to open a local backoffice. The conformance suite (ADR-0124) relies on the same two things in every backend: the command that creates an operator, and the fixed secret. *(Read through BKO-D43 of the [BKO spec](../specs/BKO-backoffice.md): production refuses the fixed secret, so `contract/conformance.env` never holds it, a `development` process of the stack does.)*
- **Two identities for one person.** The owner of a small product signs in to the product as an account and to the backoffice as an operator. The model with one identity leads to the same recommendation ("a dedicated account" for operator work); here it is the structure.
- **The main alternative, in full.** An operator is an account holding an operator grant, and a session carries an audience (public or backoffice). Choosing it removes the five operator tables and the sign-in under `/api/operator/auth`, and brings back: the session audience; an admission check in the authentication package; rules for what a public password reset does to backoffice sessions and for who may change a factor; the exemption of operators from account deletion and from the inactivity purge; attempt limits per audience; backoffice sessions labeled in the account's list of sessions; and changes to ADR-0017, ADR-0018, ADR-0079 and C08. Each of these is implemented and tested in three backends. The following hold in both models: the invitation with an enrollment code handed over by another channel, no recovery by email, the last `lead`, the fresh proof for sensitive operations, the session lifetimes, the attempt limits, encrypted secrets, and the first operator from the command line. The separate identity is the proposed choice; the owner decides (BKO-Q4).

**Depends on:** ADR-0017, ADR-0018, ADR-0019, ADR-0046, ADR-0069, ADR-0072, ADR-0074, ADR-0077, ADR-0079, ADR-0080, ADR-0085, ADR-0094, ADR-0107 (proposed separately), ADR-0114, ADR-0117, ADR-0121, ADR-0122, ADR-0124, ADR-0190.

## Sources

Checked on 2026-12-14.

- [OWASP ASVS 5.0.0](https://github.com/OWASP/ASVS/tree/v5.0.0/5.0/en): 6.3.3 (second factor; hardware and phishing-resistant at level 3), 6.8.4 (`acr`, `amr`, `auth_time` from an identity provider), 6.3.6 (no email as a factor), 7.3.1 and 7.3.2 (inactivity and absolute timeouts), 7.5.1 and 7.5.3 (re-authentication before sensitive changes and operations), 16.3.1 (authentication operations logged)
- [NIST SP 800-63B-4](https://pages.nist.gov/800-63-4/sp800-63b.html) (final, July 2025): "Verifiers SHALL offer at least one phishing-resistant authentication option" at AAL2; reauthentication times
- [CISA, Implementing Phishing-Resistant MFA](https://www.cisa.gov/sites/default/files/publications/fact-sheet-implementing-phishing-resistant-mfa-508c.pdf) (October 2022)
- [NYDFS, Twitter Investigation Report](https://www.dfs.ny.gov/system/files/documents/2026/07/Twitter-Investigation-Report.pdf) (October 2020)
- [OWASP Multifactor Authentication Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Multifactor_Authentication_Cheat_Sheet.html)
- [Playwright release notes](https://playwright.dev/docs/release-notes) and [`Credentials` API](https://playwright.dev/docs/api/class-credentials) (a virtual authenticator that "works in all browsers", since 1.61; the text does not name each browser)
- [pyotp](https://pypi.org/project/pyotp/), [py_webauthn](https://github.com/duo-labs/py_webauthn), [SimpleWebAuthn](https://www.npmjs.com/package/@simplewebauthn/server), [otplib](https://www.npmjs.com/package/otplib), [webauthn-rs](https://crates.io/crates/webauthn-rs), [totp-rs](https://crates.io/crates/totp-rs) (versions from the registries)
- Not verified: a single authoritative text stating "keep workforce and customer identity separate" as a rule. It is stated here as common practice, visible in how identity products are sold (workforce identity and customer identity as two products).
