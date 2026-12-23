# AGENTS.md

Instructions for coding agents and humans working in this repository. This file is a map: it lists commands, structure and the rules no tool fully checks. Every rule cites its decision; the full reasoning is in `docs/adr/`. Rules that linters, type checks, tests or CI already enforce are not repeated here: when one fails, its message says what to fix.

**What is built, and what is not.** The commands, the checks of the "Checked automatically" list and both nested `AGENTS.md` files describe what exists, except the items below, one line per area (a change that builds an item removes it from this list). A rule that names an item not built applies from the change that builds it.

- **File storage** (rule 8). Built: the `FileStorage` interface, its local and S3 implementations (`core/storage/`), the contract tests every implementation runs, `mise run test:storage` with its emulator, the `files` table with its states and the upload policies, the two-step upload (through the API or direct, behind one protocol) and the download (`platform/files/`, storage on the local disk chosen by `APP_STORAGE_DIRECTORY`), and the consistency tasks of ADR-0059 (stale uploads, marked files, a reconciliation that only counts), with `python -m app.storage_check`. Not built: the settings that choose the S3 implementation, the health report that shows the reconciliation's count (it is logged), the operations command that deletes orphan objects.
- **Items** (`features/items/`, the reference). Built: the table, create, read, list with sorting, edit (merge patch, `ETag` and `If-Match`), delete, the `Idempotency-Key` of the creation, the attachments, the pages (frontend) and the seed (`mise run seed`). Not built: filters, a limit of attachments per item, a cursor on the list of attachments, the cleanup of an uploaded file never attached (`backend/AGENTS.md` holds the finer gaps of each area).
- **Audit** (`platform/audit/`). Built: `audit_events`, its action registry, the recording of the organizations' actions, the privilege test, and the Activity page. Not built: the codes of the exports and of the operations, the recording of an invitation's resending and revocation, the scheduled purge of the two logs (nothing calls it).
- **Accounts** (`platform/accounts/`). Built: sign-up, the terms, the profiles, the account settings and the deletion of an account (`POST /api/account/delete`: blocked first, completed by the task of `workflows/account_deletion.py`). Not built: the data export, the failure event of a deletion that gives up, the warning of inactive accounts.
- **Organizations** (`platform/organizations/`). Built: the tables, the personal organization, the permission function, the `OrganizationContext` dependency, create, read, rename, the Activity route, the role change (several owners, the last kept, C11), the invitations (sent through the outbox, read, accepted, sent again, revoked, with their limit), leaving, the removal of a member, and the deletion of a team organization. Not built: the `Idempotency-Key` of the creation of an organization and of the creation and resending of an invitation, the lists of members and of pending invitations, the invitation page and the members page of the frontend, the deletion of an organization by its last member leaving.
- **Authentication package** (`packages/auth/`). Built: its migration series and nine tables, the session and CSRF decisions, password hashing, sign-up, sign-in, sign-out, password reset, `require_recent_authentication` with re-authentication by password, the email change, sign out everywhere, rate limiting, and the generic OIDC adapter with sign-in and re-authentication through a provider. Not built: the sign-up of a person a provider announces, the linking of a provider to a signed-in account, re-authentication by an email code.
- **Elsewhere.** Sign-up is behind the release flag `sign_up`; `platform/tasks` and `platform/email` exist.

`backend/AGENTS.md` and `frontend/AGENTS.md` add rules specific to each side; read them when working there.

## Commands

All commands go through `mise` (ADR-0035). Never call tools with versions other than the pinned ones. The git hooks are the one exception: they call the pinned tools directly on the staged files (`uv run`, `pnpm`, `mise exec` for Betterleaks), since a hook must stay within seconds (ADR-0036).

**Windows: WSL 2 only.** The project does not run on native Windows: psycopg's async mode fails there at the first query, the containers run in WSL 2 anyway, and CI tests Linux only. On Windows, work in a clone inside a WSL 2 distribution (not under `C:\`) and run every command there; `mise run setup` refuses to start otherwise (ADR-0088).

| Command | Does |
| --- | --- |
| `mise run setup` | Install tools and dependencies, start services, migrate, seed |
| `mise run dev` | Run API, worker and frontend with development services |
| `mise run test` | Backend tests (local disk storage, no S3 emulator) |
| `mise run test:storage` | S3 contract tests against the SeaweedFS emulator, started by `mise run services:storage` (ADR-0057) |
| `mise run dev:web` / `mise run build:web` | Run the frontend with hot reload / build it (`frontend/AGENTS.md`) |
| `mise run test:web` | Frontend tests |
| `mise run test:unit` | Unit tests only, backend and `scripts/`: no database or service |
| `mise run services:dev` / `mise run services:test` | Start the development or the disposable test database, with Mailpit (and, for the test one, the mock identity provider of the OIDC tests), and wait until they run (ADR-0032) |
| `mise run services:observability` | Start the optional observability stack (Grafana, traces, logs, metrics) on the loopback; nothing else needs it (ADR-0050) |
| `mise run services:storage` | Start the S3 emulator of the storage tests (a profile, never started by the other service tasks; ADR-0057) |
| `mise run test:consumer` | Build the authentication package, install it alone beside the minimal consumer application of `packages/auth/consumer-test/` and run its scenarios on a database of the test server (ADR-0073) |
| `mise run test:services` | Check the Compose services and the database roles against real services, in their own throwaway copy (needs Docker) |
| `mise run e2e` | End-to-end tests |
| `mise run conformance` | The conformance suite against the production image on the end-to-end stack (needs Docker); `IMAGE` names the backend's image (CTR-R25) |
| `mise run fuzz:api` | Fuzz `contract/openapi.json` with Schemathesis against the production image on the conformance stack: no `5xx`, every response valid for the document (needs Docker and the network). Non-blocking: the `fuzzing` workflow runs it nightly and on changes to `contract/`, never as a required check (ADR-0124, CTR-R32) |
| `mise run lint` / `mise run typecheck` | Linters / type checks, as CI runs them |
| `mise run scan:dependencies` | Scan the lockfiles for known vulnerabilities and refused licenses, as CI runs it (needs the network) |
| `mise run migrate` | Apply every series of migrations to the development database, as the owner role |
| `mise run db:revision -- -m "<message>"` | Create a migration in the application's series; never call `alembic revision` directly (ADR-0011) |
| `mise run db:check` | Fail when the models and the migrated development database differ |
| `mise run lint:migrations` | Squawk on the SQL of the migrations a change adds, compared with `BASE` (default `origin/main`); no database needed (ADR-0075) |
| `mise run test:main-on-new-schema` | Run the tests of the code on `main` (a checkout named by `MAIN_CHECKOUT`) against this checkout's migrations, as CI does (ADR-0075) |
| `mise run build:image` / `mise run test:image` / `mise run scan:image` | Build the production image / check it on a real process (needs Docker and the network) / scan it with Trivy (needs the network; ADR-0100) |
| `mise run repo:configure` / `mise run repo:check` | Bring the GitHub repository's settings (merge commits only, label `queue`, CodeQL default setup off, rulesets) to the files / report any difference. An administrator's tasks, with `gh` signed in; never run them in CI, and an agent never runs them (ADR-0210) |
| `mise run generate:contract` | Regenerate the committed API document `contract/openapi.json` from the FastAPI application, after any API change (ADR-0120) |
| `mise run generate:problem-codes` | Regenerate the backend's problem code constants from `contract/problem-codes.json`, the hand-edited source of the public codes, after any change to it (CTR-R8, ADR-0083) |
| `mise run generate:schema` / `mise run check:schema` | Regenerate the committed schema snapshot `contract/schema.sql` from the migrated test database after any migration / fail when it is stale or not reproducible (needs Docker; ADR-0121, CTR-R17) |
| `mise run generate:client` | Regenerate the frontend API client from `contract/openapi.json`, after `generate:contract` (ADR-0029, ADR-0120) |

**Images.** Rebuilding an image moves its name to the new build and leaves the old one on disk without a name, so they pile up on a developer's machine. An image built by hand carries the label `dancing.build=true` and a fixed name (`dancing-app:local`, never a timestamp or a commit hash), and the build is followed by `docker image prune --force --filter label=dancing.build=true`, which `mise run build:image` does. Never `docker system prune`, `docker image prune -a` or `--volumes` on a prune: they delete the shared base images. The end-to-end and conformance suites remove their containers, networks and volumes (`docker compose down --volumes --remove-orphans`) whatever the result.

Commits inside a branch may hold failing tests. Before proposing a pull request, `lint`, `typecheck`, `test` and, for frontend changes, `test:web` pass (ADR-0036).

## Checks

### Fast: run after every change
- Format: applied by the `pre-commit` hook
- Lint and architecture: `mise run lint`
- Typecheck: `mise run typecheck`
- Tests related to changed files: `mise run test:unit`; `mise run test:web` for frontend changes

### Tests
- Unit: `mise run test:unit`
- Backend, unit and integration: `mise run test` (prerequisite: `mise run services:test`)
- Storage: `mise run test:storage` (needs Docker; CI runs it in its `storage` job)
- Frontend: `mise run test:web`
- E2E: `mise run e2e`
- Conformance: `mise run conformance` (needs Docker; builds the image)
- Coverage: no command yet
- Base branch: `main`
- CI runs the full suite on PRs: no (end-to-end tests run only in the merge queue)

## Where things are

- `backend/src/app/`: three levels, each using only the ones below it (ADR-0003). `core/`: infrastructure, no business table. `platform/<name>/`: shared capabilities (organizations, accounts, audit, files, tasks), used only through their `api.py`. `features/<feature>/`: one folder per business feature (router, service, models, schemas); a feature never imports another feature, and cross-feature flows go in `workflows/`.
- `contract/`: what a backend must respect, in files that belong to no backend: the committed API document `openapi.json`, with the rule for operation identifiers and component names in its README (ADR-0120; spec `docs/specs/CTR-backend-neutral-contract.md`). Never edit a document by hand: change the code and run `mise run generate:contract`; after any migration run `mise run generate:schema` and commit `contract/schema.sql` with it (CTR-R17). The clients are generated from it, never from a running backend. A change there runs the checks of the clients (`ci_plan.py`).
- `pnpm-workspace.yaml`, `package.json` and `pnpm-lock.yaml` at the root: the one pnpm workspace of the Node projects `frontend`, `e2e`, `conformance` and `packages/api-client`, with a catalog for the versions they share (ADR-0102). `mise run setup` installs it all with one `pnpm install`. `packages/api-client/` is the API client generated from `contract/openapi.json` (`mise run generate:client`), never edited by hand under `src/generated/`.
- `packages/auth/`: the authentication package, a Python project of its own (its `pyproject.toml`, `.python-version`, lockfile and `AGENTS.md`), installed by the backend as a path dependency (ADR-0046). It holds its migration series, labeled `auth`, beside the application's: `alembic.ini` names it as a resource of the installed package, never a folder path (ADR-0011); it creates the seven tables (`accounts`, `sign_in_methods`, `credentials`, `sessions`, `auth_tokens`, `auth_factors`, `auth_events`), whose stored formats are in `contract/stored-formats.md`, and the rate-limit counters `rate_limit_counters` (ADR-0085) and the exchanges with an identity provider `oidc_exchanges` (ADR-0017), nine tables in all (`foundation_auth.TABLE_NAMES`); its code is in `src/foundation_auth/` and its unit tests in `tests/` (what it builds is listed under "What is built, and what is not"). Change it only for authentication work.
- `conformance/`: the conformance suite (Vitest, TypeScript, a member of the workspace): black-box tests of the API through the generated client and plain `fetch`, each response checked against `contract/openapi.json` by one wrapper; a folder per contract area (`errors/`, `config/`, `health/`, `serving/`, `auth/`, `process/` and the others), each test titled with its `CONF-` identifier of `contract/behavior-cases.md`. It is given addresses only (and, for `process/`, the engine's socket) and imports no backend code (CTR-R24). It runs on the stack of `infra/e2e/` with `infra/e2e/conformance.yml` and the settings of `contract/conformance.env` (`conformance.yml` also starts a second process of the image, and one more for each issuer of the mock identity provider of `infra/oidc/`, each behind its own port of `infra/e2e/Caddyfile.conformance`: the cases that need a second process or a provider call them by address; the `process/` cases stop one process of the stack and start others on wrong databases, through the container engine's socket, ADR-0216), as the `conformance` job of `ci.yml` (ADR-0124, ADR-0212). **A pull request that adds or changes a route adds or changes its `CONF-` cases in the same pull request**; a behavior observable from outside is tested there, not a second time in `backend/tests/` (CTR-R31).
- `e2e/` and `infra/e2e/`: the end-to-end suite (Playwright, TypeScript, its own packages and lockfile) and the stack it runs on: the production image, its database and an HTTPS proxy (Caddy), with the suite in Playwright's official container, at `https://localhost` (ADR-0101). `mise run e2e` builds the image and runs both; `infra/e2e/mail.yml` adds Mailpit, the sign-up flag and the worker's SMTP host for the tests that read an email (`e2e/tests/support/account.ts` signs up through the pages with the link read in Mailpit); a second copy of the stack on one machine changes the `E2E_*` values of `.env`. The suite runs in the merge queue only, in `.github/workflows/end-to-end.yml`; its lint and types run with `mise run lint` and `typecheck`.
- `scripts/`: the repository's own checks and the tests of its tool configuration, a small Python project of its own. `ruff.toml` at the root holds the lint and format rules of every Python file (ADR-0013); `scripts/tests/test_lint_rules.py` holds one deliberate fault per rule a decision record asks for: a rule added for a decision comes with its fault. Each Python project has its own `.python-version`, all equal (ADR-0012).
- `.github/workflows/ci.yml`: the checks of a pull request, among them `clean-start`: on a fresh runner, `mise run setup`, then `mise run dev`, and `repo_checks.clean_start` sees the API and the frontend each answer (ADR-0035). Run the same on a machine with `mise run setup` then `uv run --locked --project scripts python -m repo_checks.clean_start`. `scripts/src/repo_checks/ci_plan.py` says which jobs a changed path needs; a path no rule names needs them all. A new job, or a new folder with its own checks, changes both files together: the header of `ci.yml` says how (ADR-0037).
- `.github/workflows/pr-checks.yml`: the checks of a pull request's title, description and linked report; the rules are in `scripts/src/repo_checks/` (`pr_text.py`, and `message_rules.py`, shared with the `commit-msg` hook) (ADR-0048). The final job of `ci.yml` also refuses two decision records with the same number (`record_numbers.py`, ADR-0005).
- `.github/workflows/codeql.yml`: CodeQL's analysis of every pull request and of `main`. Its job is the only one that may write (it sends its results) and runs no command; `.github/rulesets/main-code-scanning.json` refuses a merge while an alert is open. A new language is added to its matrix (ADR-0095).
- `osv-scanner.toml`: the exceptions and corrections of the dependency scan; `.betterleaksignore`, when it exists: those of the secret scan. An exception has a reason and an expiry date, which `scripts/src/repo_checks/exception_dates.py` checks. A new lockfile is added to the `scan:dependencies` task of `mise.toml`, which also holds the accepted licenses (ADR-0078, ADR-0094).
- `renovate.json`: how dependency updates are proposed; nothing merges automatically. CI runs Renovate's validator on it, and `scripts/tests/test_renovate.py` holds the project's choices (ADR-0038).
- `.mergify.yml` and `.github/rulesets/`: the merge queue and the rulesets of `main`. Never merge a pull request, never add the label `queue`, and never push to a pull request that carries it: the queue would merge the new commits unread (ADR-0093).
- `frontend/src/features/<feature>/`, `frontend/src/routes/`; the web application's wrapper of the client is `frontend/src/lib/api/`.
- `CONTRIBUTING.md`: branches, pull requests, and the formats of specs, reports and decisions; read it before opening a pull request. `docs/conventions.md`: coding conventions; read it before writing code. `docs/architecture.md`: the levels and their boundaries. `docs/specs/<CODE>-<slug>.md`: optional feature specs, from `docs/specs/_template.md`.
- `docs/adr/README.md`: index of every technical decision. `docs/default-content.md`: what the product ships by default (pages, flows, legal pages). `docs/glossary.md`: one name per concept; use its names in code, API, interface and docs, and add a new concept there first (ADR-0090). A person's registration is an *account*, never a *user*; write US English.
- `docs/implementation-checklist.md`: points that are decided and easy to get wrong in code; read the part that matches the work in hand. `docs/README.md`: one line per document of `docs/`.
- `docs/reports/`: optional reports (`<task ID>.md`, or `<CODE>/S<n>_<task ID>.md` for a spec slice; task ID like `2026-12-04-0915Z_12_sorting`), for a pull request whose reasoning the code and spec do not show; when there is one, it follows the template (ADR-0048).
- `.agents/skills/`: skills shared by the project, one folder per skill with its `SKILL.md`; put project skills here and nowhere else. `.claude/skills` links to it for Claude Code (ADR-0004).

**To add an entity, start from `features/items/`** (built in part, see the first paragraph: for what is missing, follow the rules above and the decision records), the reference implementation: organization scoping, permissions, pagination, sorting, concurrency, attachments and tests at every level. Copy its patterns rather than inventing new ones.

## Rules

1. **Organization data.** Every organization-owned table has `organization_id`, references between such tables are composite foreign keys, and uniqueness is per organization (ADR-0044). The only exception is `audit_events`, deliberately without foreign keys and with an optional organization (ADR-0077). Routes live under `/api/orgs/{organization_id}/…` and go through the `OrganizationContext` dependency, which checks membership; services receive that context as an argument (ADR-0054).
2. **Permissions** go through `can()` (ADR-0045). A resource of another organization returns 404, not 403.
3. **Validation.** Data is parsed into typed, immutable objects at every trust boundary (requests, task arguments, webhooks, external responses, imports, settings JSONB). Permissions, quotas and states are checked again when the operation happens (ADR-0047).
4. **Async and transactions.** Database work happens only inside `async with unit_of_work(...)`, which commits before the response and re-checks session and membership when it opens; never a session from a `yield` dependency. No external I/O inside a block: read, close, call, then open a second block to write; synchronous I/O goes to a thread, substantial pure-Python computation to a process or worker; relationships are `lazy="raise"` (ADR-0009). A streaming response checks permissions before sending, keeps no transaction open while emitting, and stops when the client disconnects (ADR-0009).
5. **The database is the last guard.** Uniqueness and integrity are constraints; a uniqueness violation becomes `409`, an unknown reference `422`. Updates are atomic SQL, not read-then-write (ADR-0069).
6. **External services** are called through one adapter per service, with explicit timeouts and bounded retries (stamina), never from a transaction (ADR-0065). Webhooks are verified, stored, deduplicated and processed by a task (ADR-0066).
7. **Background work** goes through the task interface; every task is idempotent and enqueued in the business transaction (ADR-0052, ADR-0053).
8. **Files** go through `FileStorage` and the `files` table; never ad hoc storage (ADR-0055–ADR-0059).
9. **API contract.** Cursor pagination (ADR-0060); allow-listed sort and filters (ADR-0061); `PATCH` with merge semantics, no `PUT` to update a resource (ADR-0062; raw file content uses `PUT`, ADR-0058); RFC 3339 UTC instants with six fractional digits, written by the shared serializer, decimals and money as strings (ADR-0063); snake_case fields (ADR-0064); `ETag`/`If-Match` on human-edited resources (ADR-0067); `Idempotency-Key` on sensitive creations (ADR-0068). An API change stays compatible with the previous release's frontend: add first, remove one release later (ADR-0082). Errors are RFC 9457 problem details built from the public code registry; never copy an exception message, a submitted value or Pydantic's context into a response (ADR-0083).
10. **Migrations.** Every schema change has an Alembic migration with a working downgrade; migrations run with `alembic upgrade heads` (ADR-0011). Production rules (ADR-0075): a destructive change ships one release after the code stops using what it removes; renames stay in the model, not the database; one sensitive operation per revision; `CONCURRENTLY` in its own replayable revision; data backfills are batch tasks, never migrations.
11. **Tests.** A bug fix starts with a test that reproduces it. A test covering a spec requirement carries its ID in exact form: `@pytest.mark.req("RFD-R1")` in pytest, `it("RFD-R1: …")` in Vitest and Playwright (ADR-0030). Never assume generated IDs. Tests needing real commits carry `real_commit`, S3 tests carry `storage_s3` (ADR-0031, ADR-0057).
12. **Configuration.** Only `.env.example` is committed; secrets and personal data never reach logs (ADR-0050). Ports, Compose project name, database names and storage folders come from configuration, never hard-coded (ADR-0035).
13. **Translation.** No visible text written directly in the code: use a Paraglide message (frontend) or a gettext string (emails). Add the French draft translation in the same change as the English text; translate complete sentences, never fragments. Pass the application's language explicitly to `Intl` (ADR-0076).
14. **New tool, library or pattern** not covered by a decision: propose a decision first (next free number in `docs/adr/README.md`), do not add it silently (ADR-0005).
15. **Commits and pull requests** follow `CONTRIBUTING.md`: read it before your first commit. Every commit stays in `main` for good, with a title and a body saying what and why. Pull requests merge with merge commits; never squash, and never rebase or force-push a published branch (ADR-0048).
16. **Audit.** A sensitive action (membership, organization, export, account deletion, operations) writes its `audit_events` record in the same transaction, with a declared action code and only that code's allowed details. Personal data is referenced by identifier, never copied. A new sensitive action adds its code and a test that the event is written and rolled back with the action (ADR-0077).
17. **Security findings.** Never disable a security check to get a PR through. A justified exception goes in the tool's exception file with its scope, reason and expiry date (ADR-0078). GitHub Actions are referenced by full commit SHA.
18. **Retention.** A new table declares its retention or lifecycle in the retention registry, in the same change. Expiry is checked when data is read, never left to the purge (ADR-0079).
19. **Long tasks** check for abort requests between steps, so a worker can stop within its shutdown timeout (ADR-0080).
20. **Feature flags.** Unfinished work merges behind a release flag declared in the backend's flag list, off by default. Check it only at the edge: a route dependency answering 404, hidden routes and menu entries; the core receives the decision as an argument. Never put a migration or a data format behind a flag. Mark every line that exists only for the flag with `FLAG-CLEANUP(<name>): <what to remove>`, and add a test with the flag off (ADR-0089).
21. **Errors.** A business outcome a caller handles on purpose is returned, as a frozen dataclass in a union return type (`Refund | RefundExceedsPayment`), handled with `match` and `assert_never`; a bug, outage or timeout is raised and handled once at the edge. A service takes its decisions before its first write, so a returned outcome leaves nothing to undo. Route dependencies and frontend data fetching raise (ADR-0091).

When a rule seems to conflict with the task, stop and ask rather than choosing silently.

This list is deliberately short. What it leaves out is in the decision records; tools, tests and CI check what they can (ADR-0004).

## Checked automatically (not repeated above)

Feature boundaries (Import Linter in the backend, dependency-cruiser in the frontend); naming and complexity (Ruff, Biome); no bare, catch-all or silent `except` (Ruff); banned alternatives to the one way of doing common things (Ruff, Biome, Import Linter); TODOs citing a ticket and docstrings on public interfaces (Ruff); strict types (mypy, `tsc`); formatting; generated client freshness; the JSON message catalogs, the email `.po` catalogs and visible text written in the code (ADR-0076, ADR-0098); migrations in sync with models (`alembic check`); membership check on every organization route (generic test); append-only audit table (privilege test); every table declared in the retention registry (test, ADR-0079); security checks: Ruff `S`, Betterleaks, OSV-Scanner, zizmor, Trivy and CodeQL when applicable (ADR-0078); unique ADR numbers (CI, ADR-0005); PR title format and the absence of attribution lines, and the format of a report when there is one (CI); every declared flag has its `FLAG-CLEANUP` comments and every comment names a declared flag (CI, ADR-0089).

## Agents tested on this repository

ADR-0004 asks that the agents actually used are tested here and listed. A tool is listed when someone has watched it do these three things: load the root file, load the nested file when working in `backend/` or `frontend/`, and find the skills folder.

| Agent | Root `AGENTS.md` | Nested files | Skills in `.agents/skills/` | Tested |
| --- | --- | --- | --- | --- |
| Claude Code | Through `CLAUDE.md`, which imports it with `@AGENTS.md`: loaded at the start of a session (seen in a session on this repository, December 2026) | Not measured | Through the link `.claude/skills` | Root file only |

No other agent has been tried. A contributor who uses another one adds a row with what they saw; until then it is not claimed to follow this file.
