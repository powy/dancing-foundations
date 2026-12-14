# feat(db): add the database engine and Alembic with the application's series

- **Task ID:** 2026-12-12-1335Z_none_database-migrations
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 3 of 17 on build/services-and-roles, base feat/backend-skeleton
- **Feature flag:** none

## Context
The backend gets its database access: an async SQLAlchemy engine on psycopg with explicit pool settings, UTC on every connection, and a session factory that keeps objects loaded after a commit. Nothing connects at import, so the OpenAPI schema is still produced with no database. Alembic is set up with the application's series, labeled `app` so a second series can join it, and applied with `alembic upgrade heads` as the owner role, one transaction per revision, with a short lock timeout and a statement timeout on every connection (ADR-0009, ADR-0011, ADR-0075, ADR-0081).

The first revision creates the one-row `project_identity` table that the start-up check of ADR-0080 will read, and grants the application role `SELECT` on it and nothing more. `mise run migrate`, `mise run db:revision` and `mise run db:check` run the series, create a revision in the application's series, and fail on drift between the models and the database. `mise run setup` now starts the services and migrates. A `database` marker separates the tests that need the test server: `mise run test` runs them, `mise run test:unit` does not, and a new `database` CI job runs them on every change under `backend/`.

## Decisions made during the work
- To confirm: psycopg is under the LGPL-3.0-only, which ADR-0094 leaves out of the accepted licenses, so the dependency scan refused the lockfile.
  - Chosen: a proposed record, ADR-0097, to accept the license for `psycopg` and `psycopg-binary` only, and a dated exception per package in `osv-scanner.toml` (until 2027-03-12) while it is unconfirmed.
  - Alternatives: add LGPL-3.0-only to the accepted list (any later LGPL package would pass unread); renew exceptions with no decision (the habit ADR-0094 warns about); another driver (rejected by ADR-0010).
  - Logged as a decision; if wrong, change the driver or drop the exceptions.
- To confirm: the project's name in the identity table is the literal `snacky`, written in the first revision. A migration must not change once published, so the name is not read from settings; a derived project edits this revision before its first deployment, as `docs/starting-a-project.md` already says of the stored name.
- To confirm: a revision never reads the application's settings. `migrations/env.py` reads the application role's name (`APP_DATABASE_APPLICATION_ROLE`) and hands it over in `config.attributes`. Alternative: the revision calls `load_settings()`, which a later change to the settings (production refusals, renamed fields) would break for an old revision. The name is quoted as an identifier.
- To confirm: the database URLs are built in the `[env]` of `mise.toml` from the same variables as the services (`.env`, else the defaults of `.env.example`), with `urlencode_strict` and `redact`. They apply to every task, so `dev:api` also receives the owner role's URL, which the settings accept but the API does not use. Alternative: three copies of the URLs in the `migrate`, `db:revision` and `db:check` tasks. The tests delete these variables, so none can reach the development database.
- To confirm: the pool settings are typed so that a value removing a limit is refused (a size of 0 and an overflow of -1 mean "no limit" to SQLAlchemy). Defaults: size 10, overflow 5, wait 5 s, recycle 1800 s; the numbers are mine, nothing in the records fixes them.
- To confirm: `Base` has a naming convention for constraints and indexes (`pk_`, `fk_`, `uq_`, `ck_`, `ix_`), so a later migration can drop a constraint by a name that is known. No record states it.
- To confirm: the identity table keeps one row by a boolean primary key that a check forces to true, and the application role gets `SELECT` only. The start-up check will need `SELECT` on `alembic_version` too; that slice grants it.
- To confirm: the database tests use `asyncio.run` and a hand-made clone of the test server's template database, not pytest-asyncio (ADR-0030 names it, nothing installs it yet) and not the clone helper of ADR-0031. The next slice replaces the clone fixture; the sessions the clone leaves are ended by a drop that is retried a few times, because the administrator role cannot end the application role's sessions.
- To confirm: `db:check` runs against the development database; CI runs the same check inside the database tests, on a clone, instead of through a second job.
- Migration files are named `<date>_<hour><minute>_<revision>_<slug>`, so a folder listing sorts by creation time.

## Findings
- The test server's template does not pass the database-level rights on to a clone: a clone allows every role to connect. The fixture revokes them and grants them again as the initialization script does.
- The 3.14 wheel of `psycopg-binary` exists and works (`psycopg.pq.__impl__` is `binary`).
- `mise` templates read values from `.env` through `env.NAME`, not through `get_env`.
- The administrator role may end only sessions of roles it inherits, so `DROP DATABASE … WITH (FORCE)` can fail on a session the application role has just closed.

## Open points
- `project_identity` has no retention entry: no registry exists yet (ADR-0079), the slice that creates it declares the table.
- The clone fixture does not evict sessions from the template and is not safe for parallel workers; the next slice (test databases) builds the hardened helper.
- Offline SQL output (`alembic upgrade heads --sql`) works and is tested; Squawk's job comes with the migration checks.
- `ruff` does not format a revision at creation; the pre-commit hook does.

To verify on GitHub: the new `database` job runs and is required through the final check; the dependency scan passes with the two dated exceptions.

## How to check
From a fresh checkout of the branch, with Docker:
- `mise run setup`, then `mise run migrate` (nothing to apply the second time) and `mise run db:check` (`No new upgrade operations detected`).
- `mise run lint`, `mise run typecheck`, `mise run test:unit`.
- `mise run test`: the database tests, 61 in all with the unit tests of the backend.
- `mise run scan:dependencies` (needs the network).
- A drift: add a `Table(...)` to `backend/src/app/db/models.py`, run `mise run db:check` (it fails, naming the table), and remove it.
- A migration as the application role: `APP_MIGRATION_DATABASE_URL="$APP_DATABASE_URL" mise exec -- uv run --locked --directory backend alembic upgrade heads` fails with a permission error.

To verify on GitHub: the `database` job and the dependency scan, as above.

## Verification
- `mise run lint`, `typecheck`: clean. `test:unit`: 439 scripts tests and 45 backend tests pass. `mise run test`: 61 backend tests pass, 16 of them against the test server.
- `scan:dependencies`: passes with the two dated exceptions; it failed on the two psycopg packages before them.
- Seen failing on a deliberate fault: `alembic check` on a model with no migration (command output: `FAILED: New upgrade operations detected: [('add_table', Table('drifted', …))]`, and the test); a migration run as the application role (`permission denied`, CLI and test); UTC removed from the connection options (the UTC tests fail with `Asia/Tokyo`); `transaction_per_migration` switched off (the test of a failing second revision finds no `alembic_version`).
- Not arbitrated at a red-test gate: tests and code were written together as the task is small and the proofs above are of the checks themselves.
- Review (correctness, design, risk): two blocking findings, both accepted and fixed: no CI job ran the database tests, and the psycopg license failed the scan. Minor findings fixed: pool values, offline mode needing a credential, revisions reading the settings, mypy not covering `migrations/`, the incomplete rights test, a hard-coded role name, the clone's database rights, unredacted and unencoded URLs, logging in `env.py`, the setup description. Left, with reasons above: the retention entry, session eviction on the template, the one-use helper style of the tests. No second round: the fixes were each checked by the tests and the scan above.
