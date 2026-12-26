# docs(specs): propose the Nest.js backend

- **Task ID:** 2026-12-24-0342Z_none_nest-spec-documents
- **Spec / slice:** docs/specs/NEST-nestjs-backend.md, the spec itself (no slice)
- **Ticket:** none
- **PR:** none yet · Stack: 1 of 90 on docs/nest-spec-documents, base main
- **Feature flag:** none

## Context
The foundation is meant to offer a TypeScript backend, on NestJS, that a project can pick instead of the FastAPI one. This change adds the spec of that backend, a draft, and its nine decision records, all Proposed: ADR-0151 to ADR-0159. The index of the decision records lists them in a section of their own and no longer holds their numbers for records kept elsewhere. Nothing is built, and no existing record or spec is edited. Some statements of the proposed texts contradict accepted records or the contract; the report lists them by slice, and the index links to it, so that they are settled before the code that depends on them.

## Decisions made during the work
- To confirm: the texts stay as drafted, even where the review found them wrong; the faults are listed under "Open points".
  The index asks to read that list before building a slice. Alternative: correct the records now. The first two points matter most.
- To confirm: the "Consolidation notes" sections are kept.
  They cite rulings (R1 to R51) of `RECONCILIATION.md`, a file that is not in the repository, as the new header of the spec says. Alternative: remove them; no decision would change. Recorded in the agent-log.
- To confirm: some lines differ from the drafts, to cite no project stage and no document kept outside the repository.
  In the spec, numbered stages became slice IDs or "once the example feature (`items`) exists", and pointers to outside documents were removed or reworded. ADR-0151, ADR-0156, ADR-0158 and ADR-0159 changed the same way, in five places. The original list of facts that could not be checked is not in the repository; the spec now says that each record or decision states its own. Recorded in the agent-log.
- To confirm: the older documents that call the Nest.js spec or records "proposed separately" are not edited; one sentence of the index says they were written earlier. Alternative: correct each of them. Recorded in the agent-log.
- To confirm: the open questions of the spec (NEST-Q1 to NEST-Q12) keep the default answers written in its table; none is answered here.

## Open points
These two come first, because code built as written could pass every planned check:
- **NEST-S1, ADR-0157: a slow job can run twice.** The record takes back a job when its expiry passes and then calls its worker gone, but expiry measures duration. ADR-0052 asks a long task to report progress, and `contract/behavior-cases.md` defines `stalled` as a worker that has stopped. Recommended: a liveness signal, and a test that a slow live job is neither restarted nor shown as stalled.
- **NEST-S1, ADR-0155 rule 4: responses are not checked in production.** The record does not say that undeclared fields are removed, so an extra column could reach a client. ADR-0083 makes an invalid response an internal error. Recommended: parse every response through its schema in every environment, with a test in production mode.

To settle before or in the slice named:
- CTR-S13 and NEST-S0:
  - The end-to-end stack runs `alembic` directly and a `python -c` health check, and its database addresses use a SQLAlchemy form; a Node image cannot start in it.
  - `contract/commands.md` names the shared executable `python`, with arguments such as `-m app.serve`; ADR-0152 does not say its launcher must accept them.
  - NEST-R4 excludes only the private tables from the schema comparison; the tables not built yet must count as dated gaps too (ADR-0125).
  - NEST-D46 gives `BACKEND` fewer tasks than ADR-0123 does (`migrate`, `seed`, `build:image`).
- NEST-S0:
  - The repository pins Node.js 24.24.0; the spec needs 26, for `Temporal`. No slice carries the upgrade.
  - The start-up refusal covers the whole command line, so `migrate` would refuse the database it has to upgrade (ADR-0154 rule 6, NEST-R32).
  - The proof on a clean machine sets `BACKEND` only after `setup`, which has already migrated and seeded with the default backend.
  - The shared shutdown case signs in, which exists from NEST-S1. The smoke journey of NEST-R8 needs sign-up (S1) and items (S4).
  - `contract/settings.md` has two pool settings, overflow and recycling, that ADR-0153 does not map.
  - To check with the pinned versions: whether dbmate can run a `CONCURRENTLY` file that holds several statements, and whether `pg` reports a `COMMIT` that PostgreSQL turned into a rollback.
- NEST-S1: the size of Node's thread pool may have to be set before the process starts, not in the entry point (ADR-0156). Error messages of Drizzle and pg-boss may carry query values into logs and the job table. Both are to check.
- NEST-S2: ADR-0156 omits the table `oidc_exchanges` from the package's tables, as ADR-0122 does.
- NEST-S3: the unit of work of ADR-0153 always locks the membership first; ADR-0069 asks for the organization first when memberships change, or two owners can deadlock. The helper of NEST-S0 needs that mode.
- NEST-S4: ADR-0155 fingerprints the raw bytes of a request for `Idempotency-Key`; the reference uses the parsed body, so a retry with reordered fields would be refused here and replayed there. The example of ADR-0158 uses problem codes that are not in the registry.
- NEST-S5 or NEST-S7: `storage_check` is a required command of `contract/commands.md`, missing from NEST-R30. "Set maintenance" is in NEST-S7, but its table arrives with NEST-S9.
- NEST-S8: keeping the bearer token after a sensitive change contradicts ADR-0018 until ADR-0107 is accepted.
- NEST-S9: the fixed TOTP secret of the conformance settings is refused in production, and the suite runs in production settings; do not solve it by dropping the refusal. pg-boss identifies a job by a UUID, while `contract/stored-formats.md` stores `job_id` as a number.
- No slice carries NEST-R6 and NEST-R8 in the spec's table.

In the index, the sentence on held numbers is also changed by the proposal of the mobile application: the second of the two to merge has a small conflict to resolve there. The index gives 0215 as the next free number, which is taken; it was so before this change and is left as it is.

## How to check
- `git diff --stat main...HEAD` lists the spec, nine records, the index and this report, and nothing else.
- `grep -L "Status:\*\* Proposed" docs/adr/015[1-9]-*.md` prints nothing.
- `cd scripts && uv run --locked python -m repo_checks.record_numbers ../docs/adr` accepts the numbers.
- The section "Nest.js backend" of `docs/adr/README.md` has one row per record, each opening its file.

## Verification
The fast check passed: lint, types, unit, frontend and database tests, migrations, schema, secret scan, record numbers, conformance and the end-to-end smoke test; only this paragraph and the size below were written after it. Its last line: "every job of the fast check passed; left to GitHub's CI: dependencies,services,compatibility,image,image-scan,e2e (the smoke test ran)". The whole end-to-end suite was therefore not run.
No test was written: the change holds documents only, so the red-test gate did not apply.
Review: four reviews (correctness, design, risk, and a general one), then an arbiter. Risk raised three findings as blocking. The arbiter accepted two on condition that they are recorded, the first two open points above, and downgraded the third, the lock order of NEST-S3, since the spec's own proof would catch it. Three faults of the import were corrected: a lost caveat, an incomplete sentence of the index, and pointers to documents that are not in the repository. Statements about how dbmate, pg-boss, Drizzle and Node.js behave were not tested.
General review: done
Size: 1,116 added lines before this report, all documents copied from one proposal, which is why it is well above 400.
