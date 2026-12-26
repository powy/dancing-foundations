# docs(readme): show the application's pages, taken by a script

- **Task ID:** 2026-12-24-1716Z_none_readme-screenshots
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 9 of 9 on feat/organization-members-api, base docs/readme-quick-start
- **Feature flag:** none

## Context
The README described the application without showing it. It now holds four pictures: the items, one item with its attachment, the members and the activity of an organization.

`mise run screenshots` takes them again in one command. It builds the production image of the checkout, starts the end-to-end stack (ADR-0101), makes the example data through the pages, and writes the pictures in `docs/screenshots/`. Addresses and dates are fixed, so pages that did not change give the same files, and `git status` after a run names the pages that did.

A unit test holds the README, the pictures and the script to one list. A change to the README or to a picture now starts the unit tests in CI, where a change to documents started the security job only (ADR-0037).

## Decisions made during the work
- To confirm: the four pages shown are the items, one item, the members and the activity.
  - Alternative: add the sign-in or main page, which hold little to see. One more page is a call in the script and a line in the README.
- To confirm: every date in the pictures is January 15, 2026, set in the browser by the script. The rest of the pages is what the application shows.
  - Alternative: real dates. Three of the four pictures would then change at each run, whether or not a page changed.
  - Consequence: the waiting invitation reads "open until" the day the members joined. The README says the date is fixed.
- To confirm: the pictures come from the production image on the end-to-end stack, with a Playwright configuration of their own.
  - Alternative: the development server and its demo data. It shows accented text (ADR-0076), and its content depends on the state of the machine.
- To confirm: no check of CI takes the pictures again to compare them. `AGENTS.md` asks for a run after a change to a page they show.
  - Alternative: a job of the merge queue that takes and compares them. Every change to one of these pages would then need new pictures before it merges.

## Findings
- Playwright empties its output folder when it starts. With the suite's own folder, taking the pictures deleted the traces of a failed end-to-end run, so the script has its own folder.

## Open points
- The pictures are proven current when they are taken, not afterwards: a later change to a page leaves them out of date until the command is run.
- The files were compared between runs on one machine only. Another processor type may draw the text slightly differently.

## How to check
- `mise run screenshots`, then `git status`: no picture changed. It needs Docker, and never runs beside `mise run e2e` or `mise run conformance`.
- Change a visible text of the items page in `frontend/messages/en.json` and run it again: `docs/screenshots/items.png` is the one picture that changes.
- To verify on GitHub: the pictures and their two tables in the README, as GitHub displays them.

## Verification
- Red tests: the arbiter asked that the run prove it wrote each picture, then approved them. Both unit tests failed before the script existed.
- Repeated runs on unchanged pages gave identical files. With the link "New item" reworded, only `items.png` changed. With a wrong text expected on the activity page, the command failed.
- Review: behavior, code quality, security, and a general review by another model. No blocking finding. Four were fixed: the CI plan that skipped the README's test, a "page not found" that could have been taken for the page, the deleted traces, and the guide to a new project, which now lists what to remove. Two are kept as limits above: pictures that go out of date, and the single date. None was rejected.
- General review: done, findings in .agent-review/round-1/general-review.md (a working file, not kept: its findings are among those above)
- Checks, before this report was added: "ci-check: every job of the fast check passed; left to GitHub's CI: services,compatibility,image". The whole end-to-end suite ran in it (29 passed).
- Size: 255 lines added, 4 removed, without this report.
