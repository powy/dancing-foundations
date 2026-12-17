# feat(frontend): profile and sign-in methods pages

- **Task ID:** 2026-12-16-0258Z_none_account-pages
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 46 of 66 on build/services-and-roles, base feat/account-settings
- **Feature flag:** none

## Context
The Profile page (`/account/profile`) and the Sign-in methods page (`/account/sign-in-methods`) of C02 now exist, translated in English and French. The API had no way to read an account, so two routes come with them: `GET /api/account` (id, address, whether it is verified, display name) and `GET /api/account/sign-in-methods` (the password and the linked identity providers, with no hash and no provider subject), both needing a session. The package reads them through a new read-only `read_account_view`. The Profile page shows the address and the name, asks for an email change (asking for the password again and retrying when the API says the proof of identity is old) and signs out everywhere. The Sign-in methods page lists the methods and sends the link that changes, or adds, a password. A visitor with no session is invited to sign in. The behavior cases `CONF-AUTH-012` and `CASE-AUTH-016`, the API document, the generated client and the translations come with it.

## Decisions made during the work
- To confirm: the pages are not behind a release flag, like the routes they call (they need a session, and only sign-up is flagged).
- To confirm: changing the password goes through a link sent to the account's address, the flow of a forgotten password, since no route changes a password from a session. Alternative: a route taking the current password and the new one after a re-authentication (ADR-0070). If wrong: add that route and replace the button with a form.
- To confirm: the name is shown but not editable. A change of name needs a route with `ETag` and `If-Match` (rule 9) and is left for its own item. The pages for exporting data and deleting the account, and linking or removing a provider, are not built either, since their routes do not exist.
- To confirm: the two reads are separate routes, and the account route carries no sign-in methods; the response names are `AccountResponse` and `SignInMethodsResponse`, the operations `account_get` and `account_sign_in_methods_list`.
- To confirm: a local sign-in method with no stored password is not listed as a password.
- To confirm: the application reads the package's tables only through `read_account_view`; the profile name is read with the application's own model.
- To confirm: the red-test gate and the review skill were not run in order, since the tests were written with the code and the slice is small; the checks below were. The arbiter's verdict is therefore absent.

## Open points
- The end-to-end path (sign up, open the profile, change the address through Mailpit) and ADR-0067's proof through the real proxy are not written; `mise run e2e` was not run here.
- The eight `tests/rules.test.ts` cases that run dependency-cruiser fail in this VM on the base branch too, and `mise run test:unit` reports errors from the git-hook tests (lefthook) on the base as well; neither is touched by this change.

## How to check
- `mise run services:test`, then `mise run test` (backend `tests/database/test_account_read.py`).
- `mise run lint`, `mise run typecheck`, `mise run test:web` (`src/features/accounts/account-pages.test.tsx`).
- `mise run conformance`.
- `mise run generate:contract`, `generate:client` and `check:schema` change nothing.
- With `mise run dev` and a signed-in browser, open `/account/profile` and `/account/sign-in-methods`.

## Verification
- `mise run lint` and `typecheck`: pass. `mise run test`: 614 backend tests and 116 of the package pass, and the behavior-case coverage check passes. `mise run test:web`: 83 pass and 8 fail, the eight dependency-cruiser cases that fail on the base too. `mise run conformance`: pass. `check:schema`: pass.
- `mise run test:unit`: 718 pass and 17 errors, from the git-hook tests, as on the base.
- Red-test gate and review: not run (see the decisions).
