# build(infra): add the Compose services and the database roles

- **Task ID:** 2026-12-12-0357Z_none_services-and-roles
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 1 of 17 on build/services-and-roles, base main
- **Feature flag:** none

## Context
Docker Compose now provides the development database, the disposable test database and Mailpit, with ports, names and the PostgreSQL version read from the environment, and `.env.example` lists the same defaults. An initialization script creates the owner role, the application role and, on the test server only, the test administrator role (ADR-0032, ADR-0035, ADR-0081, ADR-0020). The test database keeps its data in memory with `fsync`, `synchronous_commit` and `full_page_writes` off; the development database keeps the defaults. The tasks `services:dev`, `services:test` and `test:services` are added, and a `services` job in CI runs the last one against real services, started under a throwaway project name and free ports.

## Decisions made during the work
- To confirm: the test administrator role is a member of the owner role with `INHERIT TRUE, SET TRUE`, besides `CREATEDB`. PostgreSQL refuses to copy a template database to a role that neither is a superuser nor has the owner's rights ("permission denied to copy database"), seen against the real server. Alternative: `CREATEDB` alone, with each template marked as a template by the test code. If wrong, the grant in `infra/postgres/initdb/10-roles.sh` is narrowed. ADR-0081 does not yet say this; its text may need a line.
- To confirm: the Compose file holds the defaults (`${VAR:-default}`, as ADR-0035 says) and `.env.example` repeats them; a unit test fails when the two differ (every default of every occurrence). The PostgreSQL version is the major number only (`18`), so a minor update needs no change; ADR-0007 asks for one place for the version, and this makes two, kept equal by the test. Alternative: no defaults in the Compose file, which then fails without a `.env`.
- To confirm: the application database grants `CONNECT` to the owner and application roles only, and `TEMPORARY` and `CREATE` to nobody by default. This is the most cautious reading of ADR-0081; temporary tables for the application role can be granted later.
- To confirm: `.env` is loaded by mise (`[env] _.file`) rather than by Compose's own `--env-file`, since Compose reads `.env` from the folder of the Compose file (`infra/`) and refuses a missing file given on the command line. A value in `.env` wins over one in the calling shell.
- To confirm: the `services` job and the `test:services` task are added in this change, with their path rules in `ci_plan.py` (the Compose files, `.env.example`, and the tests' own files `test_services.py`, `conftest.py`, `pyproject.toml`, `uv.lock`), so the role proofs run on every pull request that can break them. Alternative: run them by hand only.
- To confirm: the Mailpit image is pinned to `v1.29.0`, which Renovate can read; the PostgreSQL image tag is built from the variable, so Renovate does not propose a PostgreSQL major.

## Findings
- The healthcheck uses `pg_isready -h 127.0.0.1`: the temporary server of the image's initialization listens on its socket only, so a socket check reports healthy before the roles exist.
- A relative path in the Compose file is relative to its own folder, not to the repository root, so `--project-directory .` would have broken the script mount.
- The image trusts connections from its own loopback address: `psql -h 127.0.0.1` inside the container accepts any password (seen with a wrong one). The role tests therefore connect through the service name, where the password is checked.

## Open points
- Nothing has been seen on GitHub: the `services` job, and the `checks` aggregate with its new dependency, still have to run there.
- Minor review findings left for later: the role tests name the default roles and databases, so a `.env` that renames them breaks `test:services`; the initialization script runs one statement per commit, so a failure half-way leaves the volume half configured; the script is committed without the executable bit, so the image sources it and its `set -u` stays on in the entrypoint; the image-architecture test starts the whole stack to read `docker compose config`; two free ports drawn one after the other may collide.

## How to check
From a fresh checkout of the branch, with Docker:
1. `mise run test:services` starts its own copy of the services and removes it; 16 tests pass.
2. `mise run services:test` then `docker compose exec -T postgres-test psql -U postgres -d app_test -c "show fsync"` prints `off`; `services:dev` and the same command on `postgres` print `on`.
3. `mise run lint`, `mise run typecheck`, `mise run test:unit`.

To verify on GitHub: the `services` job passes in the pull request, and `checks` waits for it; a change to `infra/docker-compose.yml` alone starts `services` and `unit`.

## Verification
- `mise run test:services`: 16 passed (about 60 s), covering healthy services, durability off on the test server and on in development, the application role refused a table and `SET ROLE app_owner`, the owner refused `SET ROLE postgres`, `CREATE ROLE` and `CREATE DATABASE`, a wrong password refused, a stranger role refused by the database's `CONNECT` right, the test administrator cloning and dropping a database but refused `CREATE ROLE`, a second copy beside the first, and both images present for `amd64` and `arm64`.
- Seen failing: with the owner role created as a superuser, the three owner tests fail; with the `REVOKE ALL ON DATABASE … FROM PUBLIC` line removed, the stranger test fails (the connection succeeds); the original script restores them.
- `mise run lint`, `mise run typecheck`: clean. `mise run test:unit`: 409 passed.
- Red-test gate: the arbiter approved the tests with two blocking points, both fixed: the defaults comparison (it now checks every occurrence and allows variables the Compose file does not read) and the helper that never checked passwords (it now connects through the network). Its minor points (names fixed in the tests, over-literal checks of `mise.toml`) are left, as listed above.
- Review: round 1 with the correctness, design and risk reviewers. One blocking finding, shared by all three: the stranger-role test created its role as a role that cannot, so it passed whatever the grants; fixed (the role is created by the superuser and the refusal message is asserted) and seen failing without the revoke. Minor findings fixed: the services job now also runs for changes to the tests' support files, unused variables removed from the script, a misplaced import. The others are in the open points.
