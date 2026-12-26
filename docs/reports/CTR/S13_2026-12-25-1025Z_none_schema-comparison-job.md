# build(contract): compare a backend's migrated schema with the contract schema

- **Task ID:** 2026-12-25-1025Z_none_schema-comparison-job
- **Spec / slice:** docs/specs/CTR-backend-neutral-contract.md, slice CTR-S13 (part: the job that compares a backend's migrated schema with the contract schema)
- **Ticket:** none
- **PR:** none yet · Stack: 4 of 90 on docs/nest-spec-documents, base build/contract-comparison-gate
- **Feature flag:** none

## Context
Every backend migrates with its own tool, and all must build the same database schema (CTR-R35, ADR-0121). `mise run schema-compare -- <backend>` runs a backend's migrations on a throwaway database of the test server and compares the result with `contract/schema.sql`, leaving out only the objects its exclusion file lists. It then undoes every migration, which must give back the empty schema, and applies them again. No second backend exists yet, so the tests use a stand-in that builds the contract schema from plain SQL, in another order than Alembic. The normalization of the snapshot now also removes two session settings that `pg_dump` attaches to a neighboring object; the committed snapshot does not change.

## Decisions made during the work
- To confirm: `pg_dump` stays the source of the comparison (CTR-D29, the answer to CTR-Q12, with corrections in ADR-0121).
  Two tools gave the same normalized dump, as "Findings" shows. Alternative: the script that reads the catalogs, the fallback of ADR-0121.
- To confirm: no CI job per backend until a second backend exists (CTR-D28, as CTR-D26 for the API document).
  The tests of the comparison run in the `database` job. Each backend adds its entry to `BACKENDS` and its `schema-compare (<backend>)` job. Alternative: a job that compares FastAPI with itself, which `check:schema` nearly does.
- To confirm: the order of a table's columns is compared, as ADR-0121 says. A backend adds columns in the reference's order.
- To confirm: objects private to a backend may stay after its migrations are undone, since they are outside the comparison (ADR-0121, rule 3).
- To confirm: `fastapi` is accepted by the command, to try the comparison on real migrations.

## Findings
- The proof with a second tool: the 29 revisions of the reference, printed by `alembic upgrade heads --sql` and `alembic downgrade <head>:base --sql`, were cut into one dbmate file each, without Alembic's bookkeeping. dbmate 2.39.0 ran them as two series with two bookkeeping tables. The comparison passed, up, down and up again; with one index renamed in a file, it failed and showed the index. These files are not in the repository. They hold the reference's own SQL, so this proves the tool and the dump, not migrations written by hand.
- `pg_dump` writes `SET default_tablespace` and `SET default_table_access_method` once, before its first table, so they end the text of whichever object comes above. In the reference's dump that object is one of Procrastinate's, left out, which hid them. The stand-in showed them.
- dbmate cannot run a `CONCURRENTLY` file that holds several statements, even with `transaction:false`: PostgreSQL refuses it as inside a transaction block. The one revision concerned was reduced to its `CREATE INDEX` for the proof. ADR-0154 (rule 3) asks for a `DROP … IF EXISTS` in the same file, which cannot work as written.

## Open points
- An exclusion names an object without its PostgreSQL schema. An engine with plain names in a schema of its own, as pg-boss is believed to be (not checked), needs qualified exclusions; this belongs to the slice that builds that queue (NEST-S1).
- Rights on the database itself are not in the dump, so they are not compared. No migration changes them today.
- The migration URL has SQLAlchemy's form; another tool has to convert it in its own command.
- A standalone sequence in the contract schema would stop the stand-in, with a message that says what to add.
- Tables a backend declares as not built yet are not left out: that comes with the gap file's reader (CTR-R36).
- The CTR-S13 row of the spec gains only this report's link; its status text is behind.

## How to check
- `mise run schema-compare -- fastapi` passes. Change a name in `contract/schema.sql`: it fails and shows the line.
- `mise run test:schema-compare` runs the stand-in, with its planted differences.
- To verify on GitHub: the new step of the `database` job.

## Verification
- The new tests were seen failing before the code, and the test of the `pg_dump` settings before its fix. The 24 tests of the comparison and the 14 of the snapshot pass (14 of them on the test server).
- Arbiter, at the red-test gate: four changes required (two tests that could pass wrongly, a weak check of the tasks, an option of `psql`); all made. It also approved the two tests added for the `pg_dump` settings and the test changes that came from the review.
- Review: correctness, design, risk and a general one, then the arbiter. No finding was blocking. The unit tests, run at the same time, showed one fault of the code, a message that hid the name of the refused object: fixed. The accepted findings are fixed or written down as limits. Rejected: rewriting the status text of the slice's row; a fixed SQL file for the stand-in, which would no longer prove anything about the real contract schema.
- General review: done, findings in .agent-review/round-1/general-review.md (a local file, not kept)
- The fast check passed: lint, types, unit, frontend, database, migrations, schema, secret scan, conformance and the end-to-end smoke test; only this line was added after it. Its last line: "every job of the fast check passed; left to GitHub's CI: services,compatibility,image,e2e (the smoke test ran)". The whole end-to-end suite was therefore not run.
- Size: about 840 changed lines without this report, above 400 because of the tests (about 480 lines) and of the refactoring that lets the snapshot's code serve any backend, in commits of its own.
