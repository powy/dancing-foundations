# feat(frontend): add the not-found page and the error page

- **Task ID:** 2026-12-24-0755Z_none_not-found-and-error-pages
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 6 of 9 on feat/organization-members-api, base feat/account-settings-page
- **Feature flag:** none

## Context
An unknown address, or a page that failed, left the reader with the router's own fallback: untranslated, with no way back, and with a button that shows the failure's message. Two pages now take their place (C01, C10), in English with their French draft, each with a link to the home page.

They are set once, as the router's defaults, so every route has them. They show inside the root layout, with the footer. The error page tells nothing of the failure, which stays in the browser's console. A failed call to the API is still told by the page that made it.

## Decisions made during the work
- To confirm: the error page asks to reload in words and has no "Try again" button. A reload clears whatever state made the page fail, and C01 asks only for a way back. Alternative: a button that shows the page again without a reload.
- To confirm: the home link is the error page's only link, apart from the footer's. When the page that fails is a signed-in account's own main page, the root address sends the account back to it, so the link only tries again. Alternative: a second link to `/account/profile`, which is not redirected.
- To confirm: a failure is not reported to the server; no decision record asks for it. Alternative: send it from the router's `defaultOnCatch`, with care for personal data in the messages.
- The pages are defaults of the router rather than options of the root route: an error component on the root route alone would also catch a page's failure, but would replace the whole layout, footer included.

## Findings
- When the code of a page cannot be loaded, the router reloads the document once by itself, then throws. The error page is therefore also what an old tab shows after a deployment, if the reload did not help.
- An unknown address that looks like a file (`/nowhere.html`), or is under `/api` or `/assets`, gets the backend's `404`, not this page, as ADR-0082 decides.

## Open points
- The controlled reload of ADR-0082, which tells the person before reloading, is still not built.

## How to check
- `mise run test:web`: `frontend/src/fallback-pages.test.tsx`, on the application's own router, with one real page made to fail.
- `mise run e2e`: the last two tests of `e2e/tests/smoke.spec.ts`, against the production image: an unknown address, and a page whose code is refused.
- By hand, with `mise run dev`: open `/nowhere`, then follow "home page". French: `document.cookie = "PARAGLIDE_LOCALE=fr; path=/"` in the console, then reload.

## Verification
- Red tests: the eight frontend tests failed on the missing headings and links; the two end-to-end tests were not run before the pages existed. The arbiter approved them, with a comment added about the router's reload.
- Review: behavior, code quality, security and a general review by another model. No blocking finding. One minor finding fixed (two test titles that said more than their checks); the home link of a failing main page judged minor and left as the item to confirm above; one rejected (a rule test that failed only in the general review's sandbox).
- General review: done, findings in .agent-review/round-1/general-review.md (a working file, not kept)
- Size: 190 lines added before this report, about 150 of them tests.
- Checks: every job run passed: lint, types, unit, frontend 223, conformance 211, the whole end-to-end suite 29. "ci-check: every job of the fast check passed; left to GitHub's CI: dependencies,services,compatibility,image,image-scan".
