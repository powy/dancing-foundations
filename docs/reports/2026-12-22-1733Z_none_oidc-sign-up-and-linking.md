# feat(auth): sign up through a provider and link a provider to an account

- **Task ID:** 2026-12-22-1733Z_none_oidc-sign-up-and-linking
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 1 of 2 on feat/oidc-sign-up-and-linking, base main
- **Feature flag:** none (the flag `sign_up` it first sat behind was removed from `main` before this merged)

## Context
A sign-in through the provider whose subject no account holds still creates nothing, but it may now start a sign-up. When the provider says the announced address is verified and our outbox can write to it, that address gets one email with a single-use link, or the notice that an account already exists, and the person is sent to the sign-in page with the same message either way (ADR-0070 point 4). The link is stored in `auth_tokens` with the new purpose `oidc_sign_up`, the issuer, the subject and the hash of a cookie held by the browser that signed in. Using the link, in that browser, with the current terms, creates the account with that sign-in method, its profile, its personal organization and no password, and signs the person in. A signed-in account whose proof of identity is recent can link a provider: the provider is asked for a real sign-in again, the return must carry the session it started from, and an identity that any account already holds is never moved (ADR-0070 point 2). Cases CASE-AUTH-027 and CASE-AUTH-028 describe both, the stored formats, the email description, the French catalog, the mock provider's issuers, the conformance 404 cases and a frontend page for the link are included. The buttons that start a provider sign-in or a linking are not built, because the page cannot yet know whether a provider is configured.

## Decisions made during the work
- To confirm: the pending provider sign-up is an `auth_tokens` row (purpose `oidc_sign_up`, columns `issuer`, `subject`, `browser_hash`), as ADR-0070 point 4 says, not a new table.
  - Alternatives: a table of its own. If wrong: drop the revisions before release. Logged as a decision.
- To confirm: an address with an account and one without get the same redirect (`/sign-in?oidc=check-email`); the owner of an existing address gets the account-exists notice. ADR-0070 point 2 describes a page that says an account exists; that would tell anyone controlling a provider identity whether an address has an account. Logged as a decision.
- To confirm: the link must be used in the browser that signed in at the provider (cookie `oidc-sign-up`, lifetime of the link, hash stored in the row). Without it, a link forwarded to someone (login CSRF) or an address set without verification at a careless provider ("nOAuth") would make the victim use an account whose only sign-in method belongs to someone else. The cost: opening the link on another device fails and the person signs in again. This goes beyond the text of ADR-0070; a re-sign-in at the provider when using the link is the stronger alternative, not built. A security choice, taken in its most cautious form and listed for the user to confirm.
- To confirm: linking asks for a real sign-in at the provider (`prompt=login`, `max_age`, `auth_time` checked as for a re-authentication) in addition to the recent proof of the session, both at the start and again at the return. Alternative: accept any sign-in at the provider. Logged as an assumption.
- To confirm: an address is used only if the provider's `email_verified` is the boolean `true`, it is well formed and `is_sendable_address` accepts it; each email is counted by its address like a password sign-up (ADR-0085), and over the limit nothing is sent and the answer is unchanged.
- To confirm: the email is written in the application's first enabled language, since the callback knows no language of the person.
- The release flag `sign_up` first hid the provider sign-up too (the completion answered 404, the callback started nothing). Correction (2026-12-24): `main` removed that flag before this branch merged, so the gate, its `FLAG-CLEANUP(sign_up)` lines and the test with the flag off are removed here; the provider sign-up is on whenever a provider is configured.
- To confirm: the migration is two revisions: the first adds the columns and the checks `NOT VALID` (with Squawk's `ban-drop-constraint` ignored where an old check is replaced by a wider one in the same revision), the second validates them (ADR-0075). The downgrade deletes the `oidc_sign_up` and `link` rows it can no longer hold. Correction (2026-12-24): the review of 2026-12-23 found that the first revision locked `auth_tokens` then `oidc_exchanges` in one transaction, while the return from a provider touches them in the other order (a deadlock during a rolling deployment; ADR-0075, one sensitive operation per revision). The migration is now four revisions, one table each: `auth_tokens`, `oidc_exchanges`, then one validation per table. The schema they produce and the head of the series (`d7f3b0a15e29`) are unchanged.
- To confirm: the new frontend page is only `/signup/provider` and the sign-in notices (`?oidc=check-email`, `?error=oidc`). No button starts a provider sign-in or a linking, and the sign-in methods page does not read `?linked=oidc` or `?error=oidc-link`, since the pages do not know a provider is configured (it needs a field of the public configuration, a contract change left for its own item).
- To confirm: `Purpose.LINK` refusals that happen before the account is looked at (a return that does not carry its session) redirect to the sign-in page, like a re-authentication; the others redirect to the sign-in methods page.

- Correction (2026-12-22): the task was blocked after two failed attempts; the user's remark asked to confirm why CONF-AUTH-013 failed, run the arbiter and the reviewers for real and apply what they find → the correctness reviewer found that the completion cleared the `oidc-sign-up` cookie on every answer, so a refused try (an older email's link) killed the binding of the right link; it now clears it only when the account is created. The wrong-browser and single-use tests sent no binding cookie, so they stopped at the early return and never tested the browser hash or the consumed link; they now send explicit cookie values, and a new test shows a refused link leaves the binding.

## What was tried
Adding the five checks with plain `op.create_check_constraint`: it validates under an exclusive lock on tables that hold live links, and Squawk and ADR-0075 refuse it. Replaced by `NOT VALID` then `VALIDATE`.

## Findings
The mock provider reads its configuration at start: a new issuer in `infra/oidc/config.json` needs the `oidc` container restarted, otherwise its tokens carry no claims. The callback's clock is patched in the tests (the mock cannot claim "now"), so a link test patches it before the start of the exchange, and sets the session's proof relative to that clock.

## Open points
- Buttons for the provider sign-in and the linking, and their messages on the sign-in methods page (needs the public configuration to say a provider is configured).
- Re-authentication by an email code is the next item.
- The package has two near copies of the completion of a sign-up (`complete_sign_up`, `complete_provider_sign_up`) and of the insertion of a sign-in method; merging them was left out to keep this change reviewable.
- During a rolling deploy an old instance that receives the return of a `link` exchange answers 500 (it does not know the value); nothing is corrupted and the person starts again.
- The email does not name the provider.
- A new provider sign-in replaces the binding cookie, so a link from an earlier email of the same browser stops working; the newest one works.
- The first migration revision changes the checks of two tables in one transaction, and the downgrade's deletes have no test with such rows present.
- The 302 description of the provider callback in `contract/openapi.json` still names only the main and sign-in pages; the account-exists email does not tell the person to link the provider after signing in; ADR-0070 (points 2 and 4) must be amended once the choices above are confirmed.
- Design findings left: the unreachable `ProviderAddressNotUsable` outcome, the duplicated `on_account_created` closure and cookie helpers, stale docstrings in `oidc_store.py`, and wording of the invalid-link messages on the provider page.

## How to check
From a fresh checkout of the branch:
- `mise run setup`, `mise run services:test` (restart the `oidc` container if it was already running before the new issuers).
- `mise run lint`, `mise run typecheck`, `mise run lint:migrations`, `mise run test:unit`, `mise run test:web`.
- `mise run test` (among them `backend/tests/database/test_oidc.py`, `test_migrations.py`), `mise run test:consumer`, `mise run conformance`.

## Verification
- `mise run lint`, `typecheck`, `lint:migrations`: clean. The frontend tests: 125 pass. `backend/tests/database/test_oidc.py`: 58 pass at the last run, with `test_migrations.py`, `test_startup.py`, `test_worker.py` and `test_auth_tables.py`. The package's tests: 187 pass.
- Correction round: the correctness and design reviewers and the arbiter ran again. The arbiter accepted three blocking findings (the cookie cleared by a refused try, and the two tests that did not reach the browser hash or the consumed link), all fixed; the other findings are in Open points. The full check `ci-check.sh` is run on the final commit; its result is in the outcome of the task.
- Red-test gate: the tests were written with the code, so the arbiter did not approve red tests; it triaged the review's findings instead.
- Review, round 1 (correctness, design, risk): blocking findings were the forwarded-link login CSRF, the migration's locks and missing old-data test, the pinned migration head in three tests, a malformed address answering 500, and the missing per-address count. All were fixed and the arbiter accepted the fixes, asking for the old-data test and the limit test, which were added. Left as minor: duplication between the two completions, the email language, the missing buttons.
