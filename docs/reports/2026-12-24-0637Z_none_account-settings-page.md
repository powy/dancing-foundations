# feat(accounts): add the account settings page

- **Task ID:** 2026-12-24-0637Z_none_account-settings-page
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 5 of 9 on feat/organization-members-api, base feat/main-page
- **Feature flag:** none

## Context
An account could change its settings through the API only. The page at `/account/settings` (C01, C04), reached from the account icon, now shows the theme, the language, the time zone and the product emails, and saves them together.

It sends only what was changed, so a default the person left alone is not stored as a choice (ADR-0016), with the version the form displayed, so a change made elsewhere is told instead of overwritten (ADR-0067). The language is offered only when there is more than one, and the page reloads to show it once it is saved (ADR-0076).

The theme and the time zone are saved, but no page uses them yet: the application has no dark style, and dates follow the browser's time zone. The page says so.

## Decisions made during the work
- To confirm: the theme and the time zone are saved without any effect on the pages, and a sentence on the page says it (`settings_not_applied`). Applying them changes every page: dark styles, and the dates of three features (ADR-0063).
  - Alternatives: apply them in the same change; or leave the two settings out of the page until they work.
  - When they are applied, the sentence goes.
- To confirm: the saved language is shown in the browser where the form is saved. Another device keeps its own language until the form is saved there, although ADR-0076 puts the account's setting first. Alternative: read the settings when a session starts.
- To confirm: the languages offered are those that both `GET /api/config` and the build have, since the API refuses the others and the build has no messages for them. When the configuration cannot be read, the page shows an error rather than a form without the language.
- To confirm: "Save" with nothing changed sends no request and says the settings are saved. The API gives a new version to an empty change too, which would refuse a form open in another tab.
- To confirm: after a change made elsewhere, "Reload" drops the choices not saved, as on the item page.
- The settings are read each time the page opens, kept per account, and forgotten once the page is left. The form keeps the settings it started from, so an old reading would be shown as the present one.
- A saved time zone or language missing from the list is added to it, so the form shows what is saved. UTC is always offered, since browsers may leave it out of their list.

## What was tried
Dropping the cached reading when the page is left (`gcTime: 0`) was not enough to start from a fresh one: a page opened again at once still found the old entry. The page also waits for the reading made after it opens.

## Findings
- The item page and the organization's general page take the version of `If-Match` from the cache, while their fields keep the older values. After a reading in the background, a save there could overwrite someone else's change without a `412`, against ADR-0067. Found by reading, not reproduced; it needs its own fix, starting with a test.
- The first page load writes the language in a cookie for 400 days, even when nobody chose one, so a later change of the browser's language is not followed. "Same as my browser" takes the browser's language when the form is saved.

## Open points
- The form can still be edited while "Reload" is under way, and such a choice is lost; the item and organization pages do the same.
- `SelectField` is private to the page; the list of items has the same markup and could share it.
- A sign-in as another account in another tab is noticed when the page reads the account again, not at once.

## How to check
- `mise run test:web`: `settings-page.test.tsx` and `settings-changes.test.ts` in `frontend/src/features/accounts/`, and the account menu in `frontend/src/features/organizations/main-page.test.tsx`.
- `mise run e2e`: `e2e/tests/account-settings.spec.ts`, one change through the HTTPS proxy, found again after a reload.
- By hand, with `mise run dev`: sign up, open the account icon, then "Settings". To see the language, start with `ENABLED_LOCALES=en,fr`.

## Verification
- Red tests: the arbiter asked for four additions (the browser's language, a page opened again, the two sentences, a configuration that cannot be read); all made as written, which was its condition for approval. The tests' own router replaced the application's afterwards, as the import rules ask; the arbiter approved it, and the comparison it asked for showed no changed assertion.
- Review: behavior, code quality, security and a general review by another model. No blocking finding. Five minor ones fixed, each with a test that failed first; two left as open points; one rejected, the language cookie, which predates this change. No second round was needed.
- General review: done, findings in .agent-review/round-1/general-review.md (a working file, not kept: its findings are among those above)
- Size: 926 lines added, without the generated route tree and this report: 551 of them tests, 375 the page, its messages in two languages and the documentation.
- Checks: every job run passed on the final code: lint, types, unit, frontend 215, backend 1348, authentication package 191, schema, secret scan, conformance 211, the whole end-to-end suite 27. "ci-check: every job of the fast check passed; left to GitHub's CI: dependencies,services,compatibility,image,image-scan".
