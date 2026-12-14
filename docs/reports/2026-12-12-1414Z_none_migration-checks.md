# ci(db): lint new migrations with Squawk and run main's tests on their schema

- **Task ID:** 2026-12-12-1414Z_none_migration-checks
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 5 of 17 on build/services-and-roles, base test/test-databases
- **Feature flag:** none

## Context
A pull request that adds a migration now meets the three checks of ADR-0075. Squawk reads the SQL of each revision the change adds or modifies, written alone with `alembic upgrade <parent>:<revision> --sql`, so the tables of earlier revisions count as existing tables and an index without `CONCURRENTLY`, a constraint validated at once, a direct rename or a dropped table is refused. The offline SQL sets the same two timeouts as every online connection. A new `compatibility` job replaces the revisions of a checkout of `main` by the pull request's and runs main's tests on the schema they build, as the deployed code runs on it during a deployment. The upgrade, downgrade, upgrade test now compares the whole schema read from the catalogs, so a downgrade that leaves an object behind, or fails, is caught. Both new jobs are planned for a change to the migrations and to the files of these checks, and the final check waits for them.

## Decisions made during the work
- To confirm: Squawk is installed from its GitHub releases with mise's `github:` backend, pinned to 2.75.0 in `mise.toml`, because the mise registry does not list it. Alternatives: the `squawk-cli` package from PyPI in the `scripts` project, or npm. Not recorded as a decision record, since ADR-0075 already names the tool. If wrong: change the line in `[tools]`.
- To confirm: Renovate may not propose updates for a `github:` tool of `mise.toml`; not verified offline, and no `mise.lock` pins the binary's checksum, as for the other tools.
- To confirm: a justified Squawk exception is a `-- squawk-ignore <rule>` comment on the first line of the statement inside the revision, never in `.squawk.toml`, so it sits next to the code it excuses. Alternative: a list of excluded paths in the configuration.
- To confirm: the tests of main run with the revisions of the pull request but main's `env.py`, and without `tests/database/test_migrations.py`, which tests the revisions on disk. A change to `env.py` is covered by the pull request's own database tests; a pull request whose revisions need a new `env.py` fails in this job. Alternative: copy `env.py` too, which would fail a pull request that changes `env.py` together with code main lacks.
- To confirm: a merge revision is linted only to check that its `upgrade()` does nothing; one that changes the schema fails, asking for its own revision.
- To confirm: the schema comparison covers the `public` schema's relations, columns, indexes, constraints, types, functions, triggers and table-level rights. Extensions, other schemas, column and sequence rights are not compared; a revision that first creates one adds a query.
- To confirm: the `compatibility` job passes with a message when `main` has no backend yet, so the first backend pull requests are not blocked.

## Findings
- Squawk's default rules include `require-lock-timeout` and `require-statement-timeout`. The timeouts come from connection options online, so the offline SQL had none; it now sets them first, from the same constants.
- Alembic's own `alembic_version` table, written before the first revision, trips `prefer-text-field`; it is removed from the SQL before linting.
- The task that overlays revisions deletes the revisions of the checkout it is given. Run with the variable unset it would have emptied the developer's own folder; it now requires `MAIN_CHECKOUT` and refuses a target that is, holds or lies in the pull request's checkout.

## Open points
- The jobs, the stack of three faults in pull requests closed without merging, and the aggregate run only on GitHub.

## How to check
From a fresh checkout of the branch, with the tools installed (`mise install`):
- `mise run lint`, `mise run typecheck`, `mise run test:unit`, then `mise run test` (it starts the test services).
- Squawk on the first revision: `BASE=4b825dc642cb6eb9a060e54bf8d69288fbee4904 mise run lint:migrations` ends with `ok` (the empty tree makes every revision new).
- A fault for Squawk: add a revision whose `upgrade()` runs `op.execute("CREATE INDEX ix_name ON project_identity (name)")`, `git add -N` it, and run `BASE=HEAD mise run lint:migrations`: it names `require-concurrent-index-creation` and exits 1.
- Main on the new schema: `git archive HEAD | tar -x -C <empty folder>`, then `MAIN_CHECKOUT=<that folder> mise run test:main-on-new-schema`. With a revision that creates a table it passes; with one that drops `project_identity` it fails in `test_a_clone_is_migrated_and_owned_as_in_production`.
- Upgrade, downgrade, upgrade: `uv run --locked --directory backend pytest -m 'database or not database' tests/database/test_migrations.py -k cycle`.

To verify on GitHub: the `migrations` and `compatibility` jobs run on a pull request that changes a revision, are skipped for one that does not, and block the final check when they fail; the three faults (an index without `CONCURRENTLY`, a downgrade that does not work, a revision removing what a test on `main` uses), each in a pull request closed without merging; that `git worktree add --detach "$RUNNER_TEMP/main" HEAD^1` and `github:sbdchd/squawk` install work on the runner.

## Verification
- `mise run lint`: clean. `mise run typecheck`: no issue in 34 and 31 files. `mise run test:unit`: 471 scripts tests and 64 backend tests passed. `mise run test`: 92 passed.
- Each fault seen failing locally: the index without `CONCURRENTLY` and the dropped table are refused by Squawk (exit 1); a downgrade that does nothing or fails fails the cycle test; a revision dropping `project_identity` fails main's tests on the new schema (1 failed, 76 passed), while a revision adding a table passes (77 passed).
- Red-test gate: the new tests and their faults were written with the code; the arbiter was not asked, since each fault test is itself the proof that its check blocks.
- Review: three reviewers (correctness, design, risk). One blocking finding, from two of them, was accepted and fixed: the overlay command could delete the developer's own revisions. Fixed besides: a non-literal `down_revision`, an unlinted merge revision, the base of the diff, the timeouts not asserted. Left as minor: a wider schema comparison, `main`'s `env.py`, the duplicated pytest options of the `test` and `test:main-on-new-schema` tasks.
