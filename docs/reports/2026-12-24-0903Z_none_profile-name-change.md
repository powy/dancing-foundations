# feat(accounts): let an account change its display name

- **Task ID:** 2026-12-24-0903Z_none_profile-name-change
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 7 of 9 on feat/organization-members-api, base feat/not-found-and-error-pages
- **Feature flag:** none

## Context
Every account has a profile with a display name, which the other members of its organizations see, but nothing could set it. The profile page now has a form for it, over two new routes: `GET` and `PATCH /api/account/profile`.

A change is a merge patch (ADR-0062): `null`, or an emptied field on the page, clears the name. It needs the version it started from in `If-Match` (ADR-0067). The second of two concurrent changes is refused with `412`, and the page then offers to reload instead of overwriting.

The `profiles` table gains a `version` column, with a default that fits the existing rows and the previous release. The API only gains routes: `GET /api/account` is unchanged. The behavior is described by `CONF-CONC-002` to `CONF-CONC-005` and `CASE-CONC-004`.

## Decisions made during the work
- To confirm: the profile is a resource of its own, `/api/account/profile`, with its own version.
  - Alternative: `PATCH /api/account`. That address also answers the email address and the default organization, which change by other means and would need the same version.
- To confirm: a name has 1 to 100 characters once the spaces around it are removed, as an organization's name, and holds no NUL. Nothing else is refused, and two accounts may have the same name.
- To confirm: a name can be cleared, since it is optional from sign-up on.
- To confirm: changing the name writes no audit event and has no rate limit, like the account settings: it is not one of the sensitive actions of ADR-0077.
- To confirm: the new check on `profiles` is added and validated in one step, an exception to the recipe of ADR-0075. The default satisfies it on every row, and no populated production exists yet. The migration says so.
  - Alternative: add it `NOT VALID`, then validate it in a second revision.
- To confirm: no end-to-end test was added. The conformance suite runs the change through the HTTPS proxy, and the page's tests cover the form.
- "Save" with an unchanged name sends nothing and says the name is saved: the API gives a new version even to the same name, which would refuse a form open in another tab.
- After a saved name, everything the pages have read is marked as old. The lists of members show the name too, and their keys belong to a feature this one cannot import.

## Findings
- Seven database tests hold the identifier of the last migration and fail with each new one. One more passes without building the state it describes.
- The name of an organization accepts a NUL character, which PostgreSQL cannot store. Found by reading, not reproduced; it predates this change.

## Open points
- A form left open while another account signs in from another tab can save its name on that other account, if both profiles are at the same version and the page has not read the account again. The account settings have the same limit. Closing it means a tag bound to the account, a change of the contract to decide once for both.
- `without_defaults` is now shared inside the accounts package; items and organizations each keep a copy. One small change could move it to `core/`.
- The session is not checked a second time when the transaction opens, as on every route (`AGENTS.md`, "What is built, and what is not").

## How to check
- `mise run conformance`: `conformance/account/profile.test.ts`.
- `mise run services:test`, then `mise run test`: `backend/tests/database/test_profiles.py`, and the old profile in `test_migrations.py`.
- `mise run test:web`: `frontend/src/features/accounts/profile-name-form.test.tsx`.
- By hand, with `mise run dev`: sign in, open "Your profile" from the account icon in two tabs, save a name in the first, then another in the second. The second says the name was changed somewhere else, and "Reload" shows the first name.

## Verification
- Red tests: the arbiter approved them and recommended four additions, all made: two sessions waiting on one row, an old version on an empty change, a change of account, a failed reload.
- Review: behavior, code quality, security, and a general review by another model. One blocking finding, fixed: tests naming the previous migration head. Four minor corrections, to the cache, the contract's wording, a docstring and the migration's comment, and one test with old data. One finding rejected, the second check of the session, which is declared as not built. The rest are the open points. No second round was needed.
- General review: done, findings in .agent-review/round-1/general-review.md (a working file, not kept: its findings are among those above)
- Size: about 1,090 lines added without the generated files and this report, more than half of them tests. It is above the usual 400 because the route, its contract cases and its form are one behavior.
- Checks: every job run passed on the final code: lint, types, unit, frontend 236, backend 1353, authentication package 191, schema, migration lint, the tests of the base's code on the new schema 1309, secret scan, conformance 219, the end-to-end smoke test 7. "ci-check: every job of the fast check passed; left to GitHub's CI: dependencies,services,image,image-scan,e2e (the smoke test ran)".
