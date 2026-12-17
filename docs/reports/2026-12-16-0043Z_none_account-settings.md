# feat(backend): account settings with optimistic locking

- **Task ID:** 2026-12-16-0043Z_none_account-settings
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 45 of 66 on build/services-and-roles, base feat/sign-out-everywhere
- **Feature flag:** none

## Context
An account now has settings (C04: theme, language, time zone, product emails), read with `GET /api/account/settings` and changed with `PATCH /api/account/settings`. They are stored as one JSONB document per account in the new `account_settings` table (ADR-0016). A change names only the settings it changes, is merged into the stored document and validated whole (ADR-0062), and is written by a statement that checks the version it started from (ADR-0067). The second of two changes made from the same version gets `412`, and a change without `If-Match` gets `428`, so nothing is lost silently. The version is in the body and in the `ETag`. The behavior cases `CASE-CONC-001` to `CASE-CONC-003` and `CONF-CONC-001`, the stored format, the API document, the generated client and the schema snapshot come with it.

## Decisions made during the work
- To confirm: an account with no stored row reads the defaults at version 1 and nothing is written by a read; the first change inserts the row at version 2.
  - Alternative: write the row at sign-up, which needs a backfill for existing accounts.
  - If wrong: change the read to insert, or write the row in the sign-up transaction.
- To confirm: the document holds only what the person set, not the defaults, so a default that changes reaches whoever never chose a value (ADR-0016 evolution).
- To confirm: `null` removes a setting from the stored document (RFC 7396), so it reads its default again; for `theme` and `product_emails` it is refused with `422` by a validator, and the published schema of a change has no `default` and every field nullable (ADR-0062).
- To confirm: the API paths are `/api/account/settings` with operations `account_settings_get` and `account_settings_update`; the response has the four settings and `version`.
- To confirm: `If-Match: *`, a tag that is no version and a tag over ten digits are answered `412`; a `W/` prefix is accepted (ADR-0067). The shape of the tag stays private to a backend, except that the quoted version matches the `version` member (line added to `behavior-cases.md`).
- To confirm: an unknown `time_zone` is refused with the generic code `invalid`, and a `language` the application does not offer with `invalid_choice`. The time zone list is read once per process from the zoneinfo of the machine.
- To confirm: the settings are not audited and write no log line, since they are not a sensitive action (rule 16).
- New problem codes: none; `precondition_failed` and `precondition_required` were already in the registry and are now declared by a route (removed from the test's list of codes awaiting one).
- The red tests were approved by the arbiter after changes (a stronger concurrency test covering both write paths, the stored format and the quoted version added to the contract, the `csrf_failed` code asserted).
- Review changes taken: no defaults in the change schema (two reviewers, blocking), removal on `null`, a bounded tag parser, a cached zone list, `match` with `assert_never` for outcomes.

## What was tried
A patch model with the real defaults (`theme = "system"`) published those defaults in the API document and the generated validators, which would let a form reset untouched settings; replaced by nullable fields with no default.

## Open points
- A stored setting that the running code cannot validate (a value added by a newer release, then a rollback) makes reads and changes of that account fail with `500`. A lenient read that shows the default and keeps the stored value is the next step; no stored value can be invalid today.
- Time zone validation relies on `tzdata` arriving through another dependency, and on the system zoneinfo in development; declaring `tzdata` as a direct dependency was left out because it changes the lockfile.
- ADR-0067 asks for one update through the real proxy; it belongs with the settings page and its end-to-end path, in the next item.
- The settings page, the language recorded at sign-up as the default, and the deletion of the row with the account are not built.

## How to check
- `mise run services:test`, then `mise run test` (609 backend tests and 116 of the package; `tests/database/test_account_settings.py`, `tests/test_conditional.py`).
- `mise run lint`, `mise run typecheck`, `mise run test:unit`.
- `mise run conformance` and `mise run e2e`.
- `mise run generate:contract`, `generate:client` and `generate:schema` change nothing.

## Verification
- `mise run lint`, `typecheck`, `test:unit`: pass. `mise run test`: 609 passed, then 116 passed for the package, and the behavior-case coverage check passes. `mise run conformance`: 74 conformance tests passed, then 3 passed. `mise run e2e`: 16 passed, then 3 passed.
- Red-test gate: the arbiter answered "changes needed" on the first tests, all taken; the tests were committed before the implementation.
- Review: correctness, design and risk reviewers ran on the diff. One blocking finding (reported by two reviewers), fixed; the other findings accepted were fixed, the rest are in the open points. No second round was run: the fixes were small and are covered by tests.
