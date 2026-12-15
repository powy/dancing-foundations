# docs: describe what exists and prove the start on a clean runner

- **Task ID:** 2026-12-14-2125Z_none_closing-proofs
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 17 of 24 on build/services-and-roles, base build/repo-configure
- **Feature flag:** none

## Context
The README now opens with the quick start and its Windows warning (WSL 2 only, ADR-0088), then lists the ports, the commands a contributor uses and where to read next. The root `AGENTS.md` no longer says that everything it describes is a target: it states what is built and names what is not (file storage and `test:storage`, `features/items/`, the `platform/` capabilities, `packages/auth/`, the worker, and the membership, audit and retention checks that depend on them), and ends with the list of agents tested on the repository that ADR-0004 asks for. `backend/AGENTS.md` gains the `mise run dev` command. A new CI job, `clean-start`, runs `mise run setup` then `repo_checks.clean_start` on a fresh runner: that module runs `mise run dev`, waits until the API (`/healthz`, `/readyz`) and the frontend (its page, and `/healthz` forwarded to the API) each answer, then stops the stack and reports each address. The job is planned by `ci_plan.py` for the paths that setup and dev start (backend code and migrations, the frontend, `infra/`, `.env.example`, `mise.toml` and its own module) and joins the final check.

## Decisions made during the work
- To confirm: the agents list names Claude Code only, tested on the root file only (loaded through `CLAUDE.md`'s `@AGENTS.md` import). Nested files and the skills link were not measured, and no other agent was tried, so none is claimed; the file says so and asks the next contributor to add a row with what they saw. Alternative: list Codex, Cursor and Copilot from their documentation, which ADR-0004 does not accept as a test.
- To confirm: the check is a Python module of `scripts/` rather than shell in the workflow, so its decisions (probes from the ports, which ones are missing, when to give up) are pure functions with unit tests and a deliberate fault. It uses `http.client`, since Ruff bans `urllib.request` outside adapters (ADR-0047, ADR-0065), and the 300 s wait is a constant, long enough for a cold cache.
- To confirm: the job is planned by path, not for every change, because it installs every tool and pulls images; a change that touches none of those paths cannot break the start. A change to `ci.yml` or an unknown path still plans every job. Alternative: run it on every pull request, which spends a runner's setup on changes that cannot affect it.
- To confirm: the job sets mise up with `install: false` and lets `mise run setup` install the tools, so the job proves that `setup` does that itself. The other jobs install first.
- To confirm: the nested `AGENTS.md` files already described what exists, so only a missing command was added to `backend/AGENTS.md`. No new decision record: the job applies ADR-0035 and ADR-0037.

## How to check
From a fresh checkout of the branch, with Docker running:

- `mise run setup`, then `uv run --locked --project scripts python -m repo_checks.clean_start`: four lines beginning `ok`, exit 0, and no listener left on ports 8000 and 5173.
- Fault: occupy a port the stack needs (for example `python -m http.server 5173 --bind 127.0.0.1` in another terminal) and run the second command again: a line beginning `FAIL`, exit 1.
- `mise run lint`, `mise run typecheck`, `mise run test:unit`.

To verify on GitHub:
- The `clean-start` job's first run on a pull request that touches a path it plans (this one does, through `ci.yml`): it passes on a fresh `ubuntu-24.04` runner, within its 25 minutes, and `checks` waits for it.
- The same pull request with a deliberate fault in `mise.toml`'s `setup` task (a step that fails), closed without merging: the job fails and `checks` fails with it.
- That `jdx/mise-action` with `install: false` leaves `mise run setup` able to install the tools on the runner.

## Verification
- `mise run setup` on this machine, with the tools, images and packages already present: exit 0 in 12 s; it started Postgres and Mailpit healthy and ran `alembic upgrade heads`.
- `mise run dev`: `/healthz` 200 with the security headers, `/readyz` `{"status":"ready"}`, the frontend page 200 and its `/healthz` forwarded to the API 200.
- `repo_checks.clean_start`, real run: four `ok`, exit 0 in 6.6 s, the stack stopped afterwards. With a foreign listener on 5173: `FAIL` on the forwarded `/healthz`, exit 1. With a stale API holding port 8000: the frontend probes `FAIL`, exit 1.
- Not run: a fresh runner or an empty cache. This machine already held the pinned tools, the images and the lockfile's packages, so the cold-cache time and `mise install` from nothing are unproved here; the 300 s wait and the 25 min job limit are estimates.
- `mise run lint`: pass. `mise run typecheck`: pass. `mise run test:unit`: 236 passed, 43 deselected. 7 new tests for `clean_start` and two parametrized tests added to the CI plan tests (the job is planned for the paths that need it, and not for tests or documents), and the existing expectations updated.
- `mise run test` and `mise run test:web` were not run: no backend or frontend code changed.
- The tests were written with the code they cover; no separate review pass was run.
