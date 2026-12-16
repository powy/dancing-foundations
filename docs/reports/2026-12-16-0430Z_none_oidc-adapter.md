# feat(auth): the generic OIDC adapter, off unless configured

- **Task ID:** 2026-12-16-0430Z_none_oidc-adapter
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 48 of 66 on build/services-and-roles, base feat/rate-limiting
- **Feature flag:** none

## Context
A person can now sign in, and prove their identity again before a sensitive change, through an external OpenID Connect provider (ADR-0017, ADR-0070). It is off unless the issuer, client identifier and client secret are all set, together with the public address the provider returns to; without them the three routes answer 404 and stay in the OpenAPI document. Starting an exchange stores a short-lived server-side record (the hash of the state, a nonce and the PKCE verifier) in the new package table oidc_exchanges, consumed by one statement on return, so a replayed or forged return finds nothing. The identity token is checked for its signature (asymmetric algorithms only), issuer, audience, expiry, nonce and subject, and a re-authentication also needs a recent auth_time, failing closed when the provider returns none. A sign-in finds the account by issuer and subject only: an address a provider announces is never read, so a provider announcing an existing address attaches to nothing, and an unknown subject signs nobody in and creates nothing. The package holds the decisions and statements and calls nobody; the backend's one adapter makes the three calls to the provider (discovery, keys, token endpoint) with timeouts, and retries only the two reads. It is tested against a mock OIDC server run as a container, started with the test services. Cases CASE-AUTH-019 to CASE-AUTH-022 and CONF-AUTH-015 are added to the contract, with the settings, the stored formats and the schema snapshot.

## Decisions made during the work
- To confirm: the exchange record is a new package table, `oidc_exchanges` (one migration, retention of one day after expiry, a daily purge task), rather than a reuse of `auth_tokens`.
  - Why: ADR-0017 asks for a short-lived server-side record of the state, nonce and PKCE verifier, and `auth_tokens` has no column for the last two. The nonce and the verifier are stored in clear (the state only as a hash): they are useless without the single-use authorization code, and the row lives ten minutes.
  - Alternatives: derive the nonce and verifier from the state with a server secret (no stored secret, but a new secret to manage); put the record in the session (ADR-0017 forbids it).
  - If wrong: the migration is the one revision to drop before release; nothing else reads the table.
- To confirm: the provider's identity token is validated with joserfc (Authlib's own dependency and its documented successor to `authlib.jose`, which now warns as deprecated and would fail the package's tests, which turn warnings into errors), and Authlib itself is used for the S256 challenge.
  - Alternatives: `authlib.jose` (deprecated), Authlib's HTTP client integration (it would hide the timeouts and the no-retry of the code exchange that ADR-0065 asks to be explicit), hand-written checks (ADR-0017: primitives are never hand-written). joserfc is pinned beside Authlib in the package; httpx and stamina, named by ADR-0065, are added to the backend as runtime dependencies for the adapter.
- To confirm: an unknown subject signs nobody in and creates nothing; the person is sent to the sign-in page with `?error=oidc`. The creation of an account from a provider's first arrival (a link sent to the announced address, ADR-0070 point 4) and the linking of a provider to a signed-in account are not built here.
  - Why: both need a pending record that holds an issuer and a subject, which is a data-model choice the records leave open; the item's proof is that nothing is attached or created.
  - Alternatives: store the pending subject in `auth_tokens` (a new purpose and two columns).
- To confirm: the browser is not bound to the exchange (no second cookie), as ADR-0017 describes the record. A person who is sent a return address that an attacker started signs in to the attacker's account (login CSRF); PKCE and the state do not prevent it, since the attacker made both.
  - Alternatives: a short-lived `__Host-` cookie holding a random value whose hash is stored in the exchange, checked at the return. It is a small change if the owner wants it; it is not built because ADR-0017 says the record is the only holder.
- To confirm: the redirects after a return are fixed: `/` on success (a sign-in or a re-authentication), `/sign-in?error=oidc` on any refusal, never with a reason. The frontend has no provider button and no message for that parameter yet; this item builds no page.
- To confirm: the start of a sign-in is counted by the client address under the sign-in limit (ADR-0085), since it writes a row; the callback is not counted, since it needs a valid unexpired state. No new operation or setting.
- To confirm: the test provider is `ghcr.io/navikt/mock-oauth2-server:2.1.10` (the candidate ADR-0017 names), added to `infra/docker-compose.yml` as the service `oidc`, started by `mise run services:test`, not by `services:dev`. Its image has no shell, so the service has no health check: the tests wait for its discovery document. Its issuers, one per scenario (a known subject, no `auth_time`, another subject, an announced existing address, a wrong audience, a wrong issuer, an expired token), are in `infra/oidc/config.json`.
- To confirm: the re-authentication happy path in the backend's tests moves the application's clock (the route module's `utc_now`) to five seconds after the provider's fixed `auth_time`, since the mock cannot claim "now". The other `auth_time` cases (absent, old, in the future, before the exchange) are also covered by pure tests with tokens signed in the test.
- To confirm: the discovery document and the keys are read at each start and return, not cached (one more round trip on a rare route, and no state to invalidate on a key rotation).
- To confirm: the event log lines reuse `auth.sign_in_succeeded`, `auth.sign_in_failed`, `auth.reauthenticated` and `auth.reauthentication_failed` with the new `method` value `oidc` (`contract/stored-formats.md` updated), rather than new action codes.

## What was tried
`authlib.jose` for the token checks: it works, but it raises a deprecation warning at import, which the package's tests turn into a failure. The first version of the module held the decisions and the statements together and could not be imported without the asynchronous SQLAlchemy driver in the package's pure tests, so it was split into `oidc.py` (pure) and `oidc_store.py`.

## Findings
The mock server answers any issuer path with a discovery document, so an unreachable provider is tested with a closed port, not an unknown path. It shows a login form when the request carries `prompt=login`; the test posts that form like a browser. Its claims, including `iss` and `aud`, can be overridden per issuer, which is how the wrong-issuer and wrong-audience cases are real tokens from a real server.

## Open points
- The sign-up of a person a provider announces, the explicit linking of a provider, the frontend button and message, and the fallback of a re-authentication by an email code remain to build.
- The login CSRF described above, if the owner wants the binding cookie.
- A second provider is not supported: the settings hold one.
- Exact verification on a fresh runner of the new service in `ci.yml` is not done here: the CI jobs that start the test services start `oidc` through `mise run services:test`, but the first run on GitHub is the proof.

## How to check
From a fresh checkout of the branch:
- `mise run setup`, then `mise run services:test` (starts the test database, Mailpit and the mock provider).
- `mise run lint`, `mise run typecheck`, `mise run test:unit`.
- `mise run test` (the database tests, among them `backend/tests/database/test_oidc.py` against the mock provider, and the case coverage check).
- `mise run conformance` (needs Docker: `CONF-AUTH-015` against the production image).
- `mise run test:services` (needs Docker: the compose services, with `oidc`).

## Verification
Filled at the end of the work.
