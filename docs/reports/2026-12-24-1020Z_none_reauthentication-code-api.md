# feat(auth): re-authenticate by an emailed code

- **Task ID:** 2026-12-24-1020Z_none_reauthentication-code-api
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 2 of 3 on feat/oidc-sign-up-and-linking, base main
- **Feature flag:** none

## Context
An account made through an identity provider has no password, so it could only pass a sensitive action (change the email, delete the account, download the export) by signing in again at that provider. It can now ask for a code by email and give it back, through the API. The page that uses it comes in the next pull request.

`POST /api/auth/reauthenticate/code` sends a code of 8 digits to the account's address and answers `202`. `POST /api/auth/reauthenticate/code/complete` takes the code, makes the session's proof of identity recent and answers `204`. A code works once, for 10 minutes, in the session that asked for it, and only while the account keeps the address it was sent to; asking again replaces it. A wrong, used, expired or replaced code gets the same `403 incorrect_code`. An account that has a password gets `403 password_required` from both requests: it is still asked for its password.

Both requests are limited per client address and per account. By default an account can ask for 5 codes an hour and submit 5 in 15 minutes; past that even the right code is refused with `429`.

The code is a row of `auth_tokens` with a new purpose, which takes two migrations: one replaces the check without validating it, the next validates it. The branch it was stacked on is already in `main`, so the diff is against `main`. It is large for one behavior: about 620 lines of production code, a third of it the routes and their documentation, and the rest of the 1,700 are tests, contract texts and records. The generated client and API document come on top.

## Decisions made during the work
- To confirm: every account without a password may ask for a code, even when its provider works. ADR-0070 (point 1) allows the code only as a fallback, when neither the password nor the provider is available, so this widens an accepted security decision; the record says it awaits confirmation. Recommended: accept it. The application cannot know that a provider is unavailable, the code only works in a live session of the account, and ADR-0070 already accepts that whoever controls the email controls the account. The alternative is to refuse the code while a provider is linked, one more check in `request_reauthentication_code`.
- To confirm: the code has 8 digits, lives 10 minutes, and is stored as a plain SHA-256 of the session, the row and the digits. Someone who reads the database can find the digits by trying them all, but cannot use them without the session's token, which is stored only as a hash. Alternatives: 6 digits, or a hash keyed with a server secret.
- To confirm: two new public codes, `password_required` and `incorrect_code`, so the page knows what to ask for. The caller is signed in to the account, so they reveal nothing.
- To confirm: the default limits, 5 codes per account and 10 per address in an hour, 5 submissions per account and 30 per address in 15 minutes. The settings of the submissions are named `APP_RATE_LIMIT_REAUTHENTICATE_*`, without "code", because `fix/reauthentication-rate-limit` adds the same ones for the password. Whichever merges second keeps one copy and updates their description in `contract/settings.md`.
- To confirm: the email shows the code in its text, never in its subject, and links to the sign-in page with the advice to sign out everywhere if the person did not ask for it.
- To confirm: the conformance stack runs one more process of the image, for the mock provider's issuer `new-person`: only a provider sign-up makes an account without a password from outside.

## What was tried
- The session was first read only before the code's own transaction, as for the password. A session ended in between could spend the code and log a proof that no session held, so both services now read it again under a lock and answer `401`.

## Open points
- A sign-in locks the session it replaces, then the account; asking for a code, submitting one and blocking an account lock them the other way round. The same browser doing both at the same instant can make one request fail with a `500`; no data is damaged. The case already existed with blocking. The fix is to change the order in the sign-in.
- The password route still has no limit here: `fix/reauthentication-rate-limit` adds it.
- `EmailContext.link_lifetime_seconds` now also holds a code's lifetime. Renaming it touches emails this change does not.

## How to check
- Read `packages/auth/src/foundation_auth/reauthentication_code.py` first, then `backend/src/app/platform/accounts/reauthentication_code_routes.py`: these two files hold the behavior.
- `mise run services:test`, then from `backend/`: `uv run --locked pytest -m "" tests/database/test_reauthentication_code.py`.
- `mise run conformance` runs `CONF-AUTH-056` to `CONF-AUTH-058` on the production image.

## Verification
- Tests before the code: the arbiter first refused them and asked for five changes (a wrong field name, the configured lifetime, the missing public address, the log line of every refused code, the count kept when the request fails), then approved them.
- Review: correctness, design, risk and a general one, then one triage by the arbiter. One blocking finding: existing tests named the previous head of the migration series. Fixed, with seven others. The arbiter rejected renaming the submission limit and deferred the lock order and the field rename to the open points; the wider use of the code is the first point to confirm.
- Two departures from the triage. The conformance tests wait for a fresh limit window before the sign-up, not after it, because a session of that stack lives 30 seconds, less than the wait can last. The method logged with a proof keeps the password as its default: without it, the backend of `main` fails on this version of the package, which the compatibility check caught.
- General review: done, findings in .agent-review/round-1/general-review.md
- Checks on the last commit before this line: ci-check: every job of the fast check passed; left to GitHub's CI: dependencies,services,image,image-scan. The database, compatibility, conformance and end-to-end suites are among those that ran.
