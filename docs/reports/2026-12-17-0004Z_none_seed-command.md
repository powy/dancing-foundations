# feat(backend): add the seed command and its step in setup

- **Task ID:** 2026-12-17-0004Z_none_seed-command
- **Spec / slice:** docs/specs/CTR-backend-neutral-contract.md, slice CTR-S11 (its `seed` part)
- **Ticket:** none
- **PR:** none yet · Stack: 66 of 66 on build/services-and-roles, base feat/items-pages
- **Feature flag:** none

## Context
`python -m app.seed` creates the demo account `demo@example.org`, its profile, its acceptance of the terms in force, its personal organization and four items in it, so that `mise run setup` leaves a working application to sign in to (C10). Running it again changes nothing: the account's unique address is the guard, a second run finds it and writes nothing, and the password is not hashed again. `mise run seed` runs it as the development environment after the migration, and `mise run setup` ends with it. The command is listed in `contract/commands.md` with its arguments, exit codes and `--json` shape, and its row is checked by the contract test of the commands (CTR-R21). The only change outside the command is that `create_personal_organization` returns the identifier it writes, and that the accounts' `api.py` exports the profile and terms writers the seed uses.

## Decisions made during the work
- To confirm: the command refuses the `production` environment unless `--allow-production` is given, because the demo password is published in the repository; a public demo environment passes the flag. Logged in the agent-log.
- To confirm: the seed writes the rows a sign-up leaves (account, sign-in method, credential, terms acceptance, profile, personal organization) directly, instead of calling the sign-up routes: those need an email link and sit behind the `sign_up` flag. The cost is that a change to what a sign-up writes must be repeated in `app/seed.py`. Logged in the agent-log.
- To confirm: the demo address is `demo@example.org` and the password `demo-passphrase-2026`, both public, printed by the command.
- To confirm: the demo password is an exception of the secret scan (`.betterleaksignore`, expiring 2027-03-31), since it is published on purpose; the fingerprint is the file, the rule and the line, so it must be moved if the line of `DEMO_PASSWORD` changes.
- To confirm: the seed writes no `auth_events` row and no audit event, since nobody signed up or acted.
- To confirm: the module is `app.seed`, run as `python -m app.seed` like the other commands of `contract/commands.md`, not `app seed` as the example of ADR-0035 shows, since the application has no `app` entry point.
- To confirm: CTR-S11's status is set to `in review`; the spec's other parts of that slice were built in the items' own tasks.

## How to check
From a fresh checkout of the branch: `mise run setup`, which ends with `demo data created: sign in as demo@example.org with the password demo-passphrase-2026`; then `mise run seed` prints `demo data already there` and the rows do not change. `mise run dev` then lets that account sign in. `APP_ENVIRONMENT=production uv run --directory backend python -m app.seed` exits with 1. Tests: `mise run services:test`, then `mise run test` (`backend/tests/database/test_seed.py`, `backend/tests/test_seed_decisions.py`, `backend/tests/test_commands_contract.py`).

## Verification
- `mise run lint`, `mise run typecheck`, `mise run test:unit`, `mise run test`: pass.
- New tests: 3 without a database (demo items, production refusal, exit code 1) and 4 on a database (the rows left, the password opens the account, a second run changes nothing, the command's JSON and exit code 0 twice); the commands contract test now expects `seed`.
- `mise run seed` run twice on the development database: `created`, then `already there`.
- No red-test gate: the tests were written with the command, not before, and the arbiter was not asked.
- No review round was run.
