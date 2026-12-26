# feat(organizations): add the main page and the redirect from the root address

- **Task ID:** 2026-12-24-0540Z_none_main-page
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 4 of 9 on feat/organization-members-api, base main
- **Feature flag:** none

## Context
A signed-in account now has a page to land on (C01, ADR-0054). `/o/{organization_id}` names the organization ("Personal", in the interface's language, for the personal one), links to its items and, for a team organization, to its settings, and has an account icon in the corner with the profile and the sign-out. The root address sends a signed-in account to the main page of its default organization and keeps telling a visitor how to sign up or in. The sign-in page and an organization's settings link to it.

The interface learns where to go from a new member of `GET /api/account`, `default_organization_id`. It is the personal organization: the last organization used, which ADR-0054 puts first, is not recorded yet.

Every page that starts or ends a session now clears the query cache, as ADR-0024 asks. Before, going back after a sign-out could show the organization's page from the cache for 30 seconds.

## Decisions made during the work
- To confirm: the default organization is always the personal one for now. ADR-0054 also asks for the last one used, in a column of its own, but does not say when or by which route it is written, and the column belongs to the model of real data. Until then, a person who works in a team organization lands on "Personal" and reaches the team by its address or a link. Alternative: add the column and the route that writes it next; the API's member keeps its name.
- To confirm: `GET /api/account` names the default organization, rather than a new route that lists the account's organizations. Every page already reads the account; a list will be needed by the organization selector.
- To confirm: the account menu has the profile and the sign-out, but no settings entry (C01), since `/account/settings` has no page yet. The entry comes with that page.
- To confirm: the main page of the personal organization does not link to its settings, which C01 does not offer for it. Its activity page is linked from the settings only, so no link leads there from the main page. Alternative: link the activity page from the main page.
- To confirm: a visitor with no session stays at `/`, with the links to sign up and sign in. Alternative: send them to `/sign-in`.
- To confirm: an account with no personal organization gets `401` from `GET /api/account`, as the data export already answers. This happens while an account is being deleted, its organizations going first. An active account in that state, which would be a fault in the data, gets the same answer and nothing is logged. Alternative: tell the two apart and raise the second.
- To confirm: creating an organization and accepting an invitation still open the general page, not the new main page.
- The root address asks who is signed in on each visit (`useFreshAccount`), because a session can also start or end in another tab.

## What was tried
Sharing the loading, error and not-found states of the general page and the main page in one component. The rename form then reloaded with the former name, since the organization reached it as a property after the form was rebuilt. An existing test caught it. The two pages share the query only.

## Open points
- The last organization used, the organization selector and the alias `/o/personal` (ADR-0054) are not built.
- The items pages have no link back to the main page of a team organization; their way home leads to the personal one.
- After a sign-out everywhere or a deletion, the profile page still shows the address and its forms around the confirmation until it is left.

## How to check
- `mise run test:web`: `frontend/src/app.test.tsx` (the redirect, on the application's own router and cache) and `frontend/src/features/organizations/main-page.test.tsx`.
- `mise run test`: `backend/tests/database/test_account_read.py`. `mise run conformance`: `CONF-AUTH-059`.
- `mise run e2e`: `e2e/tests/main-page.spec.ts`.
- By hand, with `mise run dev`: open `/`, sign up, follow "home page", open the account icon, sign out, and go back.

## Verification
- Red tests: the arbiter asked for three changes (a personal organization for the accounts of five existing tests, a stronger check of the redirect with an old cache, the entry of `CONF-AUTH-059`); all made, then approved.
- Review: behavior, code quality, security and a general review by another model. Two blocking findings, both fixed: private data left in the cache after a sign-out, and the default organization missing from the glossary. Nine minor ones fixed; one rejected (always showing the link to the home page, even on that page). A second round on the corrections found nothing blocking.
- General review: done, findings in .agent-review/round-1/general-review.md (a working file, not kept: its three findings are among those above)
- Size: about 700 lines added, more than half of them tests; the clearing of the cache, asked for by the review, touches six more pages.
- Checks: every job run passed on the final code: lint, types, unit, frontend 186, backend 1348, authentication package 191, schema, secret scan, conformance 211, the whole end-to-end suite 26. "ci-check: every job of the fast check passed; left to GitHub's CI: dependencies,services,compatibility,image,image-scan".
