# feat(files): limit the bytes an organization stores

- **Task ID:** 2026-12-24-1314Z_none_storage-quota
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 5 of 7 on fix/blocked-sender-invitations, base fix/email-change-rate-limit
- **Feature flag:** none

## Context
Sign-up is open, and nothing limited what an organization could store: 25 MB a file, 20 files an item, any number of items. The files of one organization now weigh at most `APP_STORAGE_MAX_BYTES_PER_ORGANIZATION` together, 1 GiB by default. A ready file counts for its size and an open upload for the size it announced. An upload that would pass the quota answers `409` with the new code `storage_quota_reached` when it is announced, and again when the file would become ready, since the announced size is never trusted; what was stored is then removed. The item page says so in a sentence of its own, in English and French. An organization may also have at most `APP_STORAGE_MAX_PENDING_UPLOADS_PER_ORGANIZATION` uploads open, 50 by default; one more answers `409 conflict`. Two migrations add the nullable column `files.announced_size_bytes` and its check. References: ADR-0055 (amended), ADR-0058, ADR-0069, ADR-0075, `CONF-FILES-014`, `CONF-FILES-015`, `CASE-FILES-016` to `CASE-FILES-018`.

## Decisions made during the work
- To confirm: the default quota, 1 GiB per organization, the personal ones included. It is the default limit of a data export too. Alternative: another number, by setting.
- To confirm: the limit of 50 open uploads. It bounds what can be stored before it is checked, and leaves a team room for uploads that failed. Alternative: a lower number, which a few interrupted uploads use up sooner.
- To confirm: one more open upload than allowed answers the existing code `conflict`, and the page shows its general error. Alternative: a public code and a sentence of its own, which can be added later without breaking a client.
- To confirm: a new column keeps the announced size. A pending file has no size, and the database refuses one. Alternative without a migration: count each open upload as the largest file its use allows, 25 MB, which would refuse small files while others are being sent.
- To confirm: a data export does not count, so a full organization never prevents a person from exporting their data (C08), nor does a file marked `deleting`.
- To confirm: ADR-0055 is amended in place and stays Accepted; it called the quota optional. ADR-0005 allows such an edit only when no decision changes, so the alternative is a new record that refers to it.
- The total is read under a `FOR NO KEY UPDATE` lock on the organization's row, taken before the membership (ADR-0069). The organization's other writers do not wait for it. `FOR UPDATE` would make them wait, and could deadlock with the shared lock the uploads already take.

## Findings
- A refusal at publication has to mark the row `deleting` in the transaction that holds the lock. Marked just after, the row was still counted by the upload that waited, and two uploads with room for one were both refused.

## Open points
- An upload that is interrupted, or announced and never sent, holds its announced bytes and one of the open uploads until the cleanup, 24 hours later (ADR-0059). One member can use up all the open uploads of an organization this way. A file refused by an item that is full holds its bytes for as long. Freeing them earlier amends ADR-0059.
- The total is a sum over the organization's files, read twice per upload under the lock. An organization with a very large number of small files would need a stored total.
- What is in storage can pass the quota for a moment, by the open uploads whose bytes are not checked yet. What is ready never does.
- An upload announced before the column exists counts for nothing until it is published.

## How to check
- `mise run services:test`, then from `backend/`: `uv run --locked pytest tests/test_storage_quota_rules.py tests/database/test_storage_quota.py -m ""`.
- `mise run test:web` for the page.
- `mise run conformance` runs `CONF-FILES-014` and `CONF-FILES-015` with a quota of 1 MiB and three open uploads.

## Verification
- The tests were seen failing before the limits were applied. The arbiter first asked for two tests that run two real uploads at once, then approved. One upload address in a page test was corrected on the way: it named another origin than the page's, so the case did not go through the API client.
- Conformance: both cases pass. With the limit on open uploads removed, `CONF-FILES-015` fails; with the check at the announcement or the one at publication removed, `CONF-FILES-014` fails, each time on `201` or `200` where `409` is expected.
- Review: the behavior, code quality and security reviews found nothing blocking. The general review found three points the arbiter judged blocking, all fixed: tests that named the previous head of the migrations, the refusal that kept its room too long (a test reproduces it), and the missing migration test on old rows (ADR-0075). A second, narrow review of these corrections found one lint error, fixed. The minor findings left are the open points above.
- General review: done, findings in .agent-review/round-1/general-review.md
- Size: 34 files changed, 939 insertions(+), 48 deletions(-), without this report and the generated files; more than half are tests. The rest is the limit at two steps, its contract, its page and two migrations, which are not safe or observable apart.
- Lint, types, the unit, frontend (179) and database tests (1391), the schema, the tests of the base branch on the new schema (1335), conformance (215 cases) and the end-to-end smoke test (5 tests) pass. Last line of the check, run on the branch before this line was added: "every job of the fast check passed; left to GitHub's CI: dependencies,services,image,image-scan,e2e (the smoke test ran)".
