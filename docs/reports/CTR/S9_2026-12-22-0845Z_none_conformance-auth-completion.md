# test(conformance): complete the authentication cases of the suite and the address vectors

- **Task ID:** 2026-12-22-0845Z_none_conformance-auth-completion
- **Spec / slice:** docs/specs/CTR-backend-neutral-contract.md, slice CTR-S9 (the authentication part)
- **Ticket:** none
- **PR:** none yet · Stack: 1 of 3 on test/conformance-auth-completion, base main
- **Feature flag:** none

## Context
The authentication part of the conformance suite lacked what HTTP can show of the normalized address, of the emails a person receives, of the limits shared by two processes and of the refusals of a sign-in through an identity provider (CTR-R14, R15, R27, R28). This adds `addresses` to `contract/auth-vectors.json`, read by the package's own test, and the cases `CONF-AUTH-030` to `CONF-AUTH-039` of `contract/behavior-cases.md`: the vectors seen through sign-up and sign-in, the recipient, language, subject and link of the sign-up, account-exists and reset emails read against the shared catalogs of `contract/emails/`, the sign-in and sign-up limits counted across two processes of the image on one database, and the start and return of a sign-in through the mock identity provider.

The conformance stack of `infra/e2e/conformance.yml` now starts a second process of the image, the mock provider of `infra/oidc/`, and one process per issuer the application must refuse a token of (a process holds one provider). Each is behind its own port of `infra/e2e/Caddyfile.conformance`, and the suite is given their addresses and no other. The slice of the contract spec that holds the vectors and the email checks, CTR-S8, is set to in review.

## Decisions made during the work
- To confirm: the processes that hold a provider run with `APP_ENVIRONMENT=development`, because production refuses an `http` issuer and the mock provider has no certificate any process trusts. The alternatives were a TLS front for the provider with its authority given to the backend (a new mount and setting in the image), or to leave the refusals to the package's tests. Nothing the cases see depends on the environment; the application's own process stays in production settings.
- To confirm: the contract now says, in `CONF-AUTH-030` and the `sendable` flag of the vectors, that an address whose normalized form is not plain ASCII is answered `422` `invalid_format` on sign-up, since the reference's outbox refuses to send to it (`is_sendable_address`). The normalization rule in `stored-formats.md` accepts such an address; this records what the reference does and leaves a second backend free to accept it only by changing the vectors. The alternative was to make the reference accept it, a backend change outside this item.
- To confirm: the provider cases prove what a client can tell of a refusal (the redirect, the clearing of the binding cookie, no session, no reason), not that a token is refused for its own fault: no account of the stack holds a subject of the provider until a provider can be linked, so a token with a wrong audience, issuer or expiry gets the same answer as a valid one. `CASE-AUTH-020` stays the proof of the token's checks; the cases should assert a known subject once linking exists.
- To confirm: the two-process cases use plain `fetch` to the second address through the same validating wrapper, not the generated client, whose base address is global; the rate-limit secret of the stack is the same for both processes since they extend the same service.
- To confirm: `CTR-S8` is set to in review and `CTR-S9` stays todo, since this is a part of it; the report is named for S9 because the cases of CTR-R28 are its content.

## Findings
The reference refuses a sign-up for any address with a non-ASCII character (see the second decision). The contract's normalization steps and its examples (`ÉLISE@exemple.fr`) therefore describe what is stored by a path no sign-up can reach, and the vectors of those forms are proved by the package's test only.

## Open points
- Not built: running `conformance/auth/` alone against the consumer application of `packages/auth/consumer-test/` (CTR-R28, ADR-0073). The consumer answers its own routes (`/auth/sign-in`, no `Origin` proof, errors as `{detail}`, emails left in an outbox table, counters in memory), so the suite's cases cannot call it as they are; it needs a contract face (the `/api/auth/` routes with the proof, the cookie, problem documents and a mail sender) and a service in the stack. Proposed roadmap line: `conformance-auth-consumer: Run conformance/auth/ against the consumer application of the authentication package`.
- Not built here, in the next items of the stack: the process-level cases and the fuzzing job (CTR-R30, R32).
- The cases that need a linked identity (an accepted return, the account found by issuer and subject alone, a re-authentication) wait for the item that lets a provider be linked to an account.

## How to check
- `mise run lint`, `mise run typecheck`, `mise run test:unit`.
- `uv run --directory packages/auth pytest tests/test_sign_up_rules.py` reads the address vectors.
- `mise run conformance` builds the image, starts the stack with its second process and provider processes, and runs the suite: the cases `CONF-AUTH-030` to `CONF-AUTH-039` are in `conformance/auth/{addresses,emails,processes,oidc-provider}.test.ts`.
- A fault in the backend shows each case failing: mount a changed `foundation_auth/emails.py` (no lowercase) over the image and the `CONF-AUTH-030` cases fail; a different `APP_RATE_LIMIT_SECRET` on `api-second` fails `CONF-AUTH-033` and `034`.
- `mise run e2e`.

## Verification
Each new case was seen failing on a deliberate fault of the backend, run on the real stack with the changed file mounted over the image's copy:

| Fault | Cases that failed |
| --- | --- |
| the address is not lowercased | `CONF-AUTH-030` (two of three) |
| the email catalog is always the English one | `CONF-AUTH-031` and `032`, the French cases |
| a second process with another rate-limit secret | `CONF-AUTH-033` and `034` |
| the binding cookie is not checked on a return | `CONF-AUTH-038` |
| the code challenge method is `plain` | `CONF-AUTH-035` |
| the refusal's address carries a reason | `CONF-AUTH-037`, `038`, `039` |
| a refused token does not clear the binding cookie | `CONF-AUTH-038` (provider error), `039` |
| the re-authentication with no session lacks `Cache-Control` | `CONF-AUTH-036` |

The project's full check (`ci-check.sh`) passed every job, among them conformance (the whole suite on the rebuilt image, the new cases included) and `mise run e2e`, and its unit job passed after one test title scan was fixed (`mise run test:unit`: 183 passed). A review by a correctness and a design reviewer found one case that could pass without proving its claim (the announced address of a provider, now tried against an account that has it, and the mail helpers now read only mails sent to the exact address), flaky waits (now a fresh rate-limit window and a wait for a later email) and duplicated helpers (partly merged); an arbiter judged the rest minor.
