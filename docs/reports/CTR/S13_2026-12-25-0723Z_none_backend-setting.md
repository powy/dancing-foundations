# build(tooling): choose the backend the tasks act on with BACKEND

- **Task ID:** 2026-12-25-0723Z_none_backend-setting
- **Spec / slice:** docs/specs/CTR-backend-neutral-contract.md, slice CTR-S13 (part: the BACKEND setting and the suffixed tasks, tolerating an absent backend folder)
- **Ticket:** none
- **PR:** none yet · Stack: 2 of 90 on docs/nest-spec-documents, base docs/nest-spec-documents
- **Feature flag:** none

## Context
A second backend needs one switch that says which backend the common commands act on (CTR-R34, ADR-0123). `BACKEND`, `fastapi` by default, is read by `mise.toml`: setup, migrate, seed, the development servers and the image build now run the task that carries the backend's suffix, such as `migrate:fastapi`, and `dev`, `e2e` and `conformance` follow through them. A backend that is not in the repository is refused by name; no other one runs in its place. A project that keeps one backend deletes the others, so the checks of the whole repository, the dependency scan and the CI plan leave FastAPI's part out once `backend/` is gone. With the default, every task runs what it ran before. The conformance cases that count sign-in attempts now stay inside one rate-limit window: they failed when a window ended between two attempts.

## Decisions made during the work
- To confirm: the Compose files do not read `BACKEND`, although CTR-R34 and ADR-0123 (rule 5) say they do.
  `mise run build:image` builds the chosen backend under the one name `IMAGE` gives, and `e2e` and `conformance` always build first. Alternative: one image name per backend. Recorded as CTR-D25, with a pointer in both texts.
- To confirm: `BACKEND` in `.env` wins over a value given on the command line, as every other value of that file does.
  With `BACKEND=fastapi` in `.env`, `BACKEND=nest mise run migrate` runs FastAPI's migrations. `.env.example` says so and a test holds it. Alternative: leave the line commented out in the example.
- To confirm: `setup`, `dev:api` and `dev:worker` follow `BACKEND` too, and FastAPI's own commands are in tasks with the suffix `:fastapi`.
  `setup` comes from ADR-0123 (rule 6), and `dev` needs the two others. The backend tasks that dispatch nothing (`test`, `db:revision`, `generate:contract` and the like) keep their names and stay FastAPI's.
- To confirm: the checks that compare a file with FastAPI's code (the API document, the problem codes, the release flags) are left out with `backend/`.
  The kept backend needs its own, in its `lint:<backend>` task. Alternative: none works until another backend exists.
- To confirm: three tests of `scripts/` that read FastAPI's files are skipped, not failed, when that backend is absent. The registry of problem codes, which belongs to no backend, keeps a check of its own.
- To confirm: the cases of CONF-AUTH-013 are corrected here, although they do not concern `BACKEND`.
  They now wait for a fresh window, as the cases across two processes did; what they expect does not change. Alternative: a pull request of its own.

## What was tried
The wrappers first used mise's `{ task = "migrate:…" }` form. It drops the arguments, so `mise run migrate -- --sql`, which prints the SQL, would have migrated the development database. They now call `mise run "migrate:$BACKEND" --`, which passes them on.

## Findings
Without `backend/`, the deletion pull request lists the deleted files as changed, so the CI plan asked for jobs that could only fail; `ci_plan.py` now looks at which folders exist.
mise reads `*` in a task's name as a pattern, so `BACKEND` is reduced to the characters of a name.
The two cases of CONF-AUTH-013 failed now and then, whatever the backend: a sign-in window is fixed and ends on the minute, so attempts made on both sides of that instant are counted from one again, and the fourth is answered 401 instead of 429.

## Open points
- The workflows set no `BACKEND`, so CI acts on `fastapi`. A project that keeps another backend must set it there, or change the default in `mise.toml`; the steps that keep one backend are to say so.
- The end-to-end stack still runs `alembic` and a Python health check directly, so an image of another backend cannot start in it yet.
- `mise run test:image` builds the chosen backend's image, then runs tests written for FastAPI's image; they are to be split when a second image exists.
- The tests of `scripts/` tolerate a deleted `backend/`, not the deletion of its Dockerfile and `:fastapi` tasks: `test_image.py` and `test_backend_tasks.py` need them. This belongs to the same steps as the next point.
- The hook that checks FastAPI's types before a push still names `backend/`; it goes with the steps that keep one backend, which `docs/starting-a-project.md` does not hold yet.

## How to check
- `mise run migrate` runs `migrate:fastapi`. Without a `BACKEND` line in `.env`, `BACKEND=nest mise run migrate` fails with `no task migrate:nest found`.
- `cd scripts && uv run --locked pytest tests/test_backend_tasks.py tests/test_ci_plan.py` runs the real `mise.toml` with recording tools.
- In a throwaway clone, delete `backend/` and `packages/auth/`, commit, then run `mise run lint`, `typecheck`, `test:unit` and `scan:dependencies`: all pass.
- To verify on GitHub: the `clean-start` job.

## Verification
- The new tests were seen failing before the code, and those written after the review on the version reviewed. With `backend/` and `packages/auth/` deleted from a clone, lint, types, the dependency scan and the tests of `scripts/` passed (3 skipped).
- `repo_checks.clean_start`, on a fresh database: the API and the frontend answered, and no process was left after the stop.
- Arbiter, at the red-test gate: changes required (lost checks, swallowed failures, lost development settings, one existing test of the CI plan); all made. It also approved the test changes that came from the review.
- Review: four reviews (correctness, design, risk, and a general one), then the arbiter. Two blocking findings accepted and fixed: a test of the backend read the old form of `migrate`, and the wrappers dropped arguments. Nothing was rejected; two findings of the general review were deferred to the open points above, the others were fixed.
- The correction of CONF-AUTH-013, on the conformance stack: started 0.4 seconds before the end of a window, the case fails without the wait and passes with it. The arbiter approved this change of an existing test.
- Second review, on the branch with that correction: the same four, then the arbiter. One blocking finding, that this report did not cover the correction: fixed. The accepted minor ones are fixed, among them a missing test of `dev`, seen failing on a deliberate fault.
  Two findings of the general review were rejected: `packages/auth/` kept without `backend/` is not a supported state (ADR-0123, rule 10) and a test fails on it; the CI plan always reads a fresh checkout, so it may look at the folder alone.
- General review: done
- The fast check passed, conformance with 210 tests: lint, types, unit, frontend, database, services and image tests, the image scan, migrations, schema, secret scan, conformance and the end-to-end smoke test; only this section was edited after it. Its last line: "every job of the fast check passed; left to GitHub's CI: dependencies,compatibility,e2e (the smoke test ran)". The whole end-to-end suite was therefore not run.
- Size: about 770 changed lines with this report, above 400 because of the tests, which run the real `mise.toml`, of the conformance cases indented again, and of this report.
