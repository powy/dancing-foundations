# feat(db): add the authentication package with its own migration series and the autogeneration filter

- **Task ID:** 2026-12-15-1700Z_none_auth-migrations
- **Spec / slice:** none (ADR-0011, ADR-0046)
- **Ticket:** none
- **PR:** none yet · Stack: 33 of 66 on build/services-and-roles, base feat/contract-schema
- **Feature flag:** none

## Context
The authentication package (ADR-0046) becomes a Python project of its own under `packages/auth/`, named `foundation-auth` (module `foundation_auth`), with its own `pyproject.toml`, `.python-version`, lockfile and `AGENTS.md`. The backend installs it as an editable path dependency. The package holds its migration series only: one revision, labeled `auth`, that creates nothing. The tables arrive with the next item.

`alembic.ini` names the series as the resource `foundation_auth:migrations/versions`, taken from the installed package and not from a folder of the repository (ADR-0011), so `alembic upgrade heads` applies both series and the start-up check and the worker compare both. Because `:` is part of a resource reference, the ini's `path_separator` changes from `os` to `;`.

The autogeneration filter in `migrations/env.py` leaves out the tables of the other series, the queue's and the package's, on both sides of the comparison. The package says which tables it owns in `foundation_auth.TABLE_NAMES`, empty for now. Two tests prove the filter with two probe tables standing for the package's: an unchanged migrated database whose models and database both hold them autogenerates nothing, and a changed application model autogenerates exactly its operation and touches no table of the package or of the queue. A third shows what the filter prevents.

Around the series: the test template hash reads package resources, Squawk reads revisions under `packages/*/src/*/migrations/`, the schema overlay of `test:main-on-new-schema` copies the package whole and the task installs it into `main`'s environment, the CI plan treats `packages/auth/` as a migration and image path, the image build carries the package, and the dependency scan reads its lockfile. No table exists, so `contract/schema.sql` is unchanged and `check:schema` passes.

## Decisions made during the work
- To confirm: the package is named `foundation-auth` (module `foundation_auth`).
  - Why: ADR-0046 has it leave for its own repository and serve other projects, so it carries no project name, and a bare `auth` collides with common module names. Alternatives: `snacky_auth`, `auth`. Logged in agent-log.
- To confirm: the series' location is a package resource in `alembic.ini`, which forces `path_separator = ;`.
  - Why: ADR-0011 asks for the location from the installed package and the Alembic CLI, the mise tasks and the start-up check all read the ini. Alternative: build the configuration in code, which the CLI would not see. Logged in agent-log.
- To confirm: the first revision of the `auth` series creates nothing and has no `depends_on`.
  - Why: the tables belong to the next item, and the dependency runs the other way: an application revision that refers to an account declares `depends_on` the package's revision (written in `packages/auth/AGENTS.md` and `backend/AGENTS.md`). Alternative: make the package depend on the application's first revision, which a reusable package cannot name. Logged in agent-log.
- To confirm: the filter reads `foundation_auth.TABLE_NAMES` at each call and tests replace it, since the package owns no table yet.
  - Alternative: wait for the tables to test the filter, which would leave it unproved in this item.
- To confirm: five tests of `main` are deselected in `test:main-on-new-schema` (see Open points), which is more than the check had before.
- To confirm: the schema overlay copies a Python package of `packages/` whole, and `test:main-on-new-schema` installs it with `uv run --with-editable`, so it works whether or not `main` already depends on the package.
- The existing tests that assumed one row in `alembic_version` now name the application's row.
- The ci plan sends `packages/auth/` to the migration, image, conformance and clean-start jobs, as `backend/migrations/` goes.

## How to check
From a fresh checkout of the branch, with the Docker services available:
- `mise run setup`, then `mise run migrate`: both series apply; `select * from alembic_version` shows two rows.
- `mise run lint`, `mise run typecheck`, `mise run test:unit`.
- `mise run services:test`, then `mise run test`: the two filter tests are `test_a_migrated_unchanged_database_with_the_packages_tables_autogenerates_nothing` and `test_a_changed_application_model_autogenerates_only_that_change_beside_the_packages_tables` in `backend/tests/database/test_migrations.py`.
- The API and the worker refuse a database where only one series is behind: `backend/tests/database/test_startup.py` and `test_worker.py`.
- `db:revision` writes into the application's series only: `test_the_revision_task_writes_into_the_application_series_under_its_label`.
- `BASE=HEAD~1 mise run lint:migrations` lints the package's revision; `mise run check:schema` finds the snapshot fresh.

## Verification
- `mise run lint` and `mise run typecheck`: pass (mypy over the backend, `scripts/` and the package).
- `mise run test:unit`: pass (scripts: 734 passed; the package: 3 passed; the backend's unit tests).
- `mise run test`: 468 passed, among them the two filter tests, the third test showing what the filter prevents, the two-series refusals of the API and of the worker, and the revision task test (one head per series).
- `mise run check:schema`: fresh. `lint-imports`: 5 contracts kept. `BASE=HEAD~1 mise run lint:migrations`: the package's revision passes Squawk.
- `mise run test:main-on-new-schema`, on a clone of the base commit as `main`: 435 passed, with the five deselections described above.
- `mise run build:image` and `mise run test:image`: the image builds with the package, 8 passed.
- Red-test gate: the tests were written with the code, not first, so there was no arbiter gate. Review: not run as a separate loop; the checks above are all that was done.

## Open points
- `test:main-on-new-schema` deselects five tests of `main`'s code, listed in `mise.toml` with the reason: one writes a second location in the ini with `:`, which is no longer the ini's separator, and four rewrite the single row of `alembic_version` they assume. They test the tests' assumptions, not the code of `main` on the new schema: the old code starts on the two rows with a warning. The deselections can go once this change is the `main` of the check; the first run of the `compatibility` job on GitHub shows it. The job was run here on a clone of the base commit, not on GitHub's `main`.
- The test server keeps migrated templates named by a hash that an older helper computes without the package's series: on a server that has run the older tests, `main`'s tests find a template without the `auth` row. A fresh server, as in CI, has none. Restart the test service to clear it.
- The package's lockfile is a second one for the dependency scan to read; its dependencies are the same two libraries as the backend's.
- The package has no security test suite and no consumer project yet (ADR-0046, ADR-0073): they come with the authentication items.
