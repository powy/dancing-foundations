# build(contract): let a backend declare dated gaps and show them in a parity table

- **Task ID:** 2026-12-25-1139Z_none_conformance-gaps-reader
- **Spec / slice:** docs/specs/CTR-backend-neutral-contract.md, slice CTR-S13 (part: the gap file's reader, and the parity table it generates)
- **Ticket:** none
- **PR:** none yet · Stack: 5 of 90 on docs/nest-spec-documents, base build/schema-comparison-job
- **Feature flag:** none

## Context
A backend beside the reference may be behind it, but only openly and for a limited time (ADR-0125, CTR-R36). It lists the operations, cases and tables it has not built in `backend-<name>/conformance-gaps.toml`, each with a reason and an end date. The comparison of the API documents, the comparison of the schemas, the conformance run and the check of the `CASE-` tests leave out what is declared. They still fail on any other difference, and on a gap whose date is reached. `docs/backends.md` shows what each backend lacks, in a table generated from these files that `mise run lint` keeps fresh. No second backend exists yet, so the tests use stand-ins.

## Decisions made during the work
- To confirm: the format of an entry (CTR-D30): one `[[gaps]]` table with one of `case`, `operation` or `table`, a `reason`, and `expires`, the first day the gap no longer holds. A file with an unknown key or an incomplete entry is refused whole.
  ADR-0125 lists the contents, not the names of the keys.
- To confirm: what depends on a gap goes with it (CTR-D30): the components only a declared operation used; for a table, its constraints, indexes, triggers, rights and sequences, the foreign keys of other tables that refer to it, and the functions that name it or that only its triggers run.
  Alternative: declare each of them, for which the record has no kind of entry.
- To confirm: an expired gap fails the four checks of its backend and not `mise run lint` (CTR-D31), so a late backend never stops the reference's pull requests. Alternative: fail everywhere, as an expired security exception does.
- To confirm: `docs/backends.md` is written by hand except its table (CTR-D32), since ADR-0125 also gives it the closed list of accepted differences.
- To confirm: the reference cannot declare a gap: a `backend-fastapi/conformance-gaps.toml` is refused.
- To confirm: the conformance run skips declared cases with a name filter given to Vitest by the driver. The suite does not change, and the hooks of a group whose tests are all skipped do not run. Alternative: a skip in the suite's setup file, which would run after those hooks.

## Open points
- A `CONF-` case that goes through every operation of the document, such as `CONF-ORG-001`, has to be declared while one operation is missing, and then proves nothing of the routes already built. The first slice of a second backend should give the suite the declared operations, so that these cases skip only those.
- A declared gap that is in fact built is not reported: the entry has to be removed by the change that closes it.
- A security scheme used only by declared operations is not left out of the documents: the contract has none today.
- A project that keeps one backend deletes `docs/backends.md`; the step that says so (CTR-R38) must also remove the check from `lint` and its tests.
- The CTR-S13 row of the spec gains only this report's link; its status text is behind.

## How to check
- `mise run test:unit` and `mise run test:schema-compare` run the tests, stand-ins included.
- Create `backend-standin/conformance-gaps.toml` with an entry for `items_list`: `mise run lint` says the page is stale, and `mise run generate:parity` updates it. With a past date, `mise run contract-compare -- standin` fails on the expired gap. Delete the folder afterwards.

## Verification
- The new tests were seen failing against empty functions before the code, then pass. On the real contract, leaving out all the tables leaves only the rights on the schema, and leaving out any one operation leaves no broken reference.
- The filter of the conformance run is tested with the real Vitest on a planted suite. It has not been run through the stack with a declared case, since no backend has one.
- Arbiter, at the red-test gate: two tests added (an expired gap does not fail the page; `lint` runs the check), the rest approved.
- Review: correctness, design and risk found nothing blocking. The arbiter made one finding of the general review blocking: an operation with no identifier could disappear with its path, unseen. It is fixed with a test seen failing first, as are the accepted minor findings (the reference refused, functions told apart by arguments, sequences, comments, constraint triggers, the CI jobs of the reader). Accepted without code: the limit on security schemes. Left as it is: a description made of exactly a component's reference, which would fail loudly. Rejected: rewriting the slice's status text.
- General review: done, findings in .agent-review/round-1/general-review.md (a local file, not kept)
- The fast check passed: lint, types, unit, frontend, database, migrations, schema, secret scan, conformance and the end-to-end smoke test; only this line was added after it. Its last line: "every job of the fast check passed; left to GitHub's CI: dependencies,services,compatibility,image,image-scan,e2e (the smoke test ran)". The whole end-to-end suite was therefore not run. `mise run test:schema-compare`, which it does not include, passed on the same code (15 tests).
- Size: about 1,650 changed lines without this report, above 400: about 900 are tests, and the four checks had to read the file together for a declared gap to mean one thing.
