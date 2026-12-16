# feat(contract): list the first behavior cases, the job statuses and the first commands

- **Task ID:** 2026-12-15-1506Z_none_contract-behavior-cases
- **Spec / slice:** docs/specs/CTR-backend-neutral-contract.md, slice CTR-S3
- **Ticket:** none
- **PR:** none yet · Stack: 28 of 66 on build/services-and-roles, base feat/contract-settings
- **Feature flag:** none

## Context
`contract/behavior-cases.md` now lists the first rules a document cannot express: a rollback leaves no job, a commit leaves exactly one, a killed worker's job is retried, a failing commit gives an error and not `200`, and no transaction is open during an external call. Each is a `CASE-` with its source and the reason HTTP cannot see it, and each is proved by an existing backend test that now carries `@pytest.mark.req("CASE-…")`. The file also writes the shape of a job shown outside the engine (`id`, `status`, `stalled`, `created_at`). A check in `scripts/` refuses an identifier whose area is outside the closed list of ADR-0124, a repeated one, and a line without its source or, for a `CASE-`, its reason; `mise run test` then reads the backend's JUnit report and fails when a `CASE-` of the list has no passing test, or a test names one the list lacks. The backend's conftest writes each `req` marker into the report, so the check needs nothing from pytest but the report.

The job status mapping is one function, `job_status`, in `platform/tasks/status.py`, reached through the task interface: the engine's seven words map to `pending`, `running`, `succeeded`, `failed`, `canceled`, and `stalled` is a boolean kept only on a running job. `contract/commands.md` gives the executable every image exposes (`python`, the one the FastAPI image runs), the process commands `serve` and `worker`, and the required command `migrate`, with a backend test that the file matches the image and that each command starts (CTR-R11 start, CTR-R13, CTR-R21 start, CTR-R22).

## Decisions made during the work
- To confirm: the executable name is `python`, and the commands are its arguments (`-m app.serve`, `-m app.worker`, `-m alembic upgrade heads`).
  The spec says the name the FastAPI image already uses; the image's `CMD` is `python -m app.serve`, and it has no wrapper program. The alternative was to add a console script (`app serve`) and rename the Dockerfiles and the stacks, which CTR-Q14 lists as the cost of the other answer. `migrate` is written as `python -m alembic …`, which is the same program the end-to-end stack runs as `alembic upgrade heads`.
- To confirm: `serve` has no fixed exit code on refusal (any non-zero), while `worker` has `1`. Only the worker sets its own code (`REFUSED_EXIT_CODE`); `serve`'s refusal comes from uvicorn's start-up failure. Fixing a number would need a change to `serve`, which this slice does not make.
- To confirm: `migrate` has no `--json`, written as "none". It prints for a person, and no test or stack reads it. The column is in the file so that CTR-S12 can fill it for the commands that need it.
- To confirm: five cases plus `CASE-JOBS-004` for the status mapping, so six in all, with `JOBS` for the job cases and `TXN` for the two transaction cases (ADR-0124 areas). The failing-commit case is `TXN`, not `ERR`, because what it proves is about the commit, not the error format.
- To confirm: the cases are written to be true of any backend, not of the FastAPI one: `CASE-TXN-001` names the `500` and the code `internal_error`, which the FastAPI backend and the error contract (ADR-0083) give; if CTR-S4 renames the code, the line changes with it.
- To confirm: `CASE-JOBS-004` is a `CASE-` though a pure function has no database reason to hide: no route or command shows a job yet, so HTTP cannot see it. When a surface shows jobs, a `CONF-JOBS-` case may replace it; its number is never reused.
- To confirm: the JUnit report is `backend/junit-report.xml`, git-ignored, written by `mise run test` (not `test:unit`: the database cases need the database), and `mise run lint` checks the list's form only. The coverage check therefore runs wherever `mise run test` does, which is the CI job that runs it. The alternative, a report from `test:unit`, would fail on the database cases, which are `deselected` there.
- To confirm: `conftest.py` records the requirement identifiers with an autouse fixture, for every test, not only the `CASE-` ones, so `CTR-R…` identifiers are in the report too; the check reads only `CASE-`.
- To confirm: `CONF-` entries are validated in form but not matched with tests; there is no conformance suite yet. The two-way check of `CONF-` against test titles (CTR-R11, R12 in the test plan) comes with CTR-S5.
- Not done, on purpose: the cookie, CSRF, `ETag`, idempotency, cursor, order-of-checks, indistinguishable-answer and email parts of CTR-R11, and `contract/stored-formats.md`. Nothing that they describe is built; each arrives with its slice.

## How to check
From a fresh checkout of the branch: `mise run lint` (the list's form), `mise run typecheck`, `mise run test:unit`, and, with `mise run services:test` up, `mise run test`, whose last step prints nothing and exits `0` when every `CASE-` has a passing test. To see the check fail, delete a `@pytest.mark.req("CASE-…")` line from `backend/tests/database/test_tasks.py` and run `mise run test` again, or add a line with an area of `QUEUE` to `contract/behavior-cases.md` and run `mise run lint`.

## Verification
`mise run lint` and `mise run typecheck` pass. `mise run test:unit`: 335 backend tests passed (85 deselected, database tests) and the scripts' tests passed, among them the planted case with no passing test. `mise run test` against the test server: 420 passed in 62 s, then the coverage check passed on the real report. No red-test gate or review round was run separately: the case tests are existing tests that gained a marker, the new tests were written with the code they check, and no arbiter or reviewer was called.
