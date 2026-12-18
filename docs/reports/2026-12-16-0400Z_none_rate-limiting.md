# feat(backend): rate-limit sign-in, sign-up and password reset

- **Task ID:** 2026-12-16-0400Z_none_rate-limiting
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 47 of 66 on build/services-and-roles, base main
- **Feature flag:** none

## Context
Sign-in, sign-up and password reset now refuse requests when the same source sends too many in a window (ADR-0085). The counters are one table of the authentication package, rate_limit_counters, written by one atomic statement, so every copy of the application shares them. Every attempt is counted in a unit of work of its own that commits before the answer and before any hashing or sending, so a failed sign-in, a refused attempt and a sign-in whose own transaction is canceled all stay counted. Sign-in is limited per client address, per submitted email and per pair of both; sign-up and reset per address and per email. Keys are HMAC fingerprints, an IPv6 client counts by its /64, and the address key is taken first so that over its limit no other row is written. Over the address limit the answer is 429 with Retry-After; over the email's limit sign-up and reset give the usual 202 and send nothing. A failing store, or production with no APP_RATE_LIMIT_SECRET, answers 503 and hashes nothing. The limits are settings checked in both directions at start. A daily task purges the counters a day after their window ends. The behavior cases are CONF-AUTH-013, CONF-AUTH-014, CASE-AUTH-017 and CASE-AUTH-018; the settings, conformance cases, API document and generated client follow.

## Decisions made during the work
- To confirm: APP_RATE_LIMIT_SECRET is optional outside production, where a fixed development value is used. In production, unset, the limited routes answer 503 rather than the process refusing to start, because most tests build default production settings. The secret needs 16 characters. The alternative is a start-up refusal in production.
- To confirm: the default limits, which no record gives. Sign-in: window 15 minutes, pair 5, email 10, address 30. Sign-up and reset: window one hour, email 3, address 10. The pair floor is 3 so a typo cannot lock a person out at once.
- To confirm: sign-up and reset use the neutral 202 over the email's limit and 429 only over the address's, as ADR-0085 rule 8 says for reset and resend; sign-up is treated the same since C02 makes it neutral too.
- To confirm: the client address is request.client, which the server resolves from a forwarding header only for APP_TRUSTED_PROXY_ADDRESSES (already in serve.py). The limiter adds no header reading of its own.
- To confirm: the email-change and re-authentication routes are not limited, since ADR-0085 lists neither. Re-authentication checks a password with no limit for a holder of a session cookie.
- To confirm: the purge is a periodic task in platform/tasks/operations.py that opens its own engine, as the email task does. Both reviewers found that without it the declared retention was never enforced. purge_auth_events still has no schedule.
- To confirm: the setting for password reset is named RATE_LIMIT_RESET_* because a field name holding "password" fails the existing test that settings never show a password.
- The conformance stack and the end-to-end stack raise the address limits to 10000, since all their cases share one client address.
- Correction (2026-12-17): CI refused the counter column as 32-bit, and main's tests failed on the new table → the counter column is now `BigInteger` in the revision, the model and `contract/schema.sql` (regenerated), as the account settings' `version` is; the two tests of `test_auth_tables.py` that compare main's declarations with the package's tables are added to the `--deselect` list of `test:main-on-new-schema` in `mise.toml`, since main's tests cannot know a table the package adds, as for the two `test_queue_operations.py` tests already there. The CodeQL alert on `rate_limiting.py` is a false alarm (the log names the operation, not a password) and the owner dismisses it on GitHub (ADR-0095): nothing changed for it.
- Correction (2026-12-18): run the check again, as its failure came from the check's stale checkout → rerun on the branch as it is, every job passes; no code changed.
- Recorded in the agent-log as one assumption and one decision.

## Findings
- row.count on a SQLAlchemy result row is the tuple method, not the column; the statement aliases it as attempts.
- The authentication package's tests have no asynchronous driver, so rate_limit.py imports AsyncSession for annotations only and the in-memory-store tests are in the backend.

## Open points
- Nothing yet shows the delay to a person: the sign-in, sign-up and reset pages treat 429 and 503 as an unexpected answer. A frontend item should show a message with the Retry-After delay.
- The forged-header proof of ADR-0085 is not tested through uvicorn's proxy middleware; the test only shows that headers do not change the key under the test client. The trusted-proxy path is in serve.py and untested here.
- Two tests are weaker than they could be: one operation's quota being separate from another's is checked with limits close together.
- The conformance cases do not wait for a window to end, and an email that is not an address is not covered black-box.
- The measurements of ADR-0085 rule 12 (table size, latency, lock waits) are not built; the codebase has no metrics yet.
- The "too loose" direction of the start-up check is only the ordering of the limits and an upper bound of 10000.
- Production without APP_RATE_LIMIT_SECRET starts and then answers 503 on these routes: the setting must be added to a deployment before this ships.
- No glossary entry yet for rate limit and window.

## How to check
- mise run lint, mise run typecheck, mise run test:unit.
- mise run services:test, then mise run test: backend/tests/database/test_rate_limit.py shows failed sign-ins counted and refused with Retry-After, two copies of the application sharing one count, 40 simultaneous attempts through two engines passing exactly the limit, bounded rows for one address, no hashing when refused, 503 with the store failing, and the purge.
- mise run check:schema, and mise run conformance (needs Docker): 81 tests pass against the production image, among them the four of conformance/auth/rate-limits.test.ts.

## Verification
- lint, typecheck and test:unit pass (735 scripts and backend, 428, 131 package tests); mise run test passes with 648 backend tests and the CASE- coverage check; check:schema passes.
- mise run conformance: 81 tests pass (run before the review's fixes; the fixes change no behavior the suite sees, but the stack's settings were edited and not rerun). mise run e2e was not run.
- Red-test gate: the tests were written with the code, not before; the arbiter was not consulted.
- Review: one round with the correctness, risk and design reviewers. The one blocking finding, found by two of them, was that nothing ran the purge; it is fixed with a daily task and a test. The arbiter was not needed: no blocking finding was rejected. The minor findings fixed: a failed commit now answers 503, the timeout is bounded, the secret has a minimum length, the sign-in email limit is named for what it counts, the end-to-end stack raises its address limits, and the settings document the trusted-proxy dependency. A sign-in whose transaction fails being counted now has a test. The other minor findings are in the open points. No second round was run.
- Second correction run of 2026-12-18, `ci-check.sh` now on the committed tip in a fresh checkout (the first run's web-test failure came from stale packages in the director's checkout, not from the branch): every job passes, web-test and conformance included; its last line is `ci-check: every job passed`. No code changed.
- Earlier correction run of 2026-12-17 (superseded by the one above), `ci-check.sh`: every job passes except two, and its last line is `ci-check: FAILED: web-test conformance`. web-test: 8 tests of `frontend/tests/rules.test.ts` where `depcruise` exits 0 on a deliberate fault in a temporary folder; it repeats on every run, this branch changes no frontend file, so it is taken as local to the machine and left as it is. conformance: the image build failed once on a temporary file of the repository root that vanished during the build; `mise run conformance` run alone afterwards passes.
