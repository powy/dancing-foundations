# feat(backend): sort the items and bound the queries of each endpoint

- **Task ID:** 2026-12-16-2032Z_none_items-listing
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 62 of 66 on build/services-and-roles, base feat/items-entity
- **Feature flag:** none

## Context
The list of items takes a `sort` from three declared orderings: newest first (the default), oldest first, and by title then newest first (ADR-0061). Each pages by cursor with the identifier breaking ties; the cursor of the title order also holds the title the page stopped at and, like every cursor, is bound to its ordering, so one made for another ordering is refused with `422` on `["query", "cursor"]`, and so is an unknown `sort` on `["query", "sort"]`. The title order has its own index, built concurrently by a revision of its own. A trace-based test bounds the SQL statements of each items endpoint (create 5, list 4, get 4, delete 5) and checks that the count does not grow with the number of items. The contract document, the schema snapshot, the generated client and the behavior cases (`CONF-ITEMS-008`, `CASE-ITEMS-012` to `017`) come with it. Not built here: the filter by creator and the search in the title that ADR-0061 names for items, the edit with `ETag`, `Idempotency-Key`, the pages and the seed.

## Decisions made during the work
- To confirm: only the three orderings of ADR-0061 are declared, and its filter by creator and search in the title are left out.
  Why: the item's scope is pagination and sorting, and a declared option is kept for good (ADR-0082). Alternatives: add both now.
- To confirm: the list's query is one model (`ItemListQuery`) rather than three parameters.
  Why: the route would otherwise have six arguments, which the linter refuses; the activity route keeps its separate parameters.
- To confirm: the cursor's length limit is worked out from the title limit (1,776 characters) instead of 512, which raises `maxLength` in the generated client.
  Why: a title of 200 characters in some scripts made a cursor the list itself refused. Alternative: keep the title out of the cursor and seek by the position of the row, which needs a second query.
- To confirm: the keyset condition of the title order adds a redundant `title >=` bound.
  Why: PostgreSQL cannot seek an index with the bare OR. Alternative: a row comparison, which cannot mix the two directions.
- To confirm: the title index is built `CONCURRENTLY` with a session `statement_timeout` of 30 minutes, reset after, although the table is new.
  Why: Squawk refuses a plain index build, and the revision is a reference to copy. Alternative: put the index in the revision that creates the table.
- To confirm: the bound on queries is the measured number, asserted by equality.
  Why: a lower count, or zero if the spans stop being recorded, then shows too. Alternative: a margin above the measure.
- To confirm: `CASE-ITEMS-013` now covers only a forged title cursor without a title; the unknown sort and the cursor of another order are left to `CONF-ITEMS-008` (CTR-R31). The walk with inserts (`CASE-ITEMS-014`) stays in the backend tests.
  Why: the first is observable from outside; the second needs rows inserted straight into the database. Alternative: a conformance case.

## Findings
- The conformance run shows the same five failing cases of the organizations as on the parent branch (`CONF-ORG-002`, `005`, `009`, `011` twice); all the items' cases pass.
- The first versions of the title order had a cursor that could exceed its own length limit and a condition that read every row before the cursor; both were found in review and fixed.

## Open points
- The list's plan test runs the order without a cursor condition; the seek on the title is shown by reading the condition, not by a test.
- Each ordering is written in three functions of the service (order, condition, position); a fourth ordering would justify one record per ordering.

## How to check
From a fresh checkout of the branch: `mise run setup`, then `mise run lint`, `mise run typecheck`, `mise run test` (`CASE-ITEMS-012` to `017` in `backend/tests/database/test_items.py`) and `mise run conformance` (`CONF-ITEMS-008`). `mise run generate:contract`, `generate:schema` and `generate:client` leave no difference, and `BASE=<parent commit> mise run lint:migrations` passes.

## Verification
- `mise run lint`, `mise run typecheck`: pass.
- `mise run test`: 982 passed in the backend, 182 in the authentication package; the coverage check of the `CASE-` cases passes.
- `mise run conformance`: the items' cases pass; the five organization failures above are the only ones.
- Red-test gate: the tests were written with the code in the same branch, and the arbiter judged the review's blocking findings instead of the tests beforehand; no separate verdict on the tests exists.
- Review: three reviewers. Three blocking findings, all accepted by the arbiter and fixed: the cursor's length, the seek on the title, and a case duplicating a conformance one. Fixed minor findings: the title kept by an assertion, the count asserted exactly, the loop cap of the page walk, the migration's timeout, the public description of the ordering type, the line of `AGENTS.md`. Left as minor: the plan test with a cursor, the one-record-per-ordering refactor, `CASE-ITEMS-014` possibly moving to conformance.
