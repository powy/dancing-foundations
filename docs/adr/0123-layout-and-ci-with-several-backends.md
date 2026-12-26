# ADR-0123: Repository layout, process interface and CI with several backends: one folder per backend, a `contract/` folder, a `conformance/` project, the same process interface

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Repository and project structure
- **Priority:** P1 (paths are written in every record, instruction file, CI rule and image build)
- **Related:** extends ADR-0001 and the proposed ADR-0102 and ADR-0103, which stay as written; uses ADR-0120 to ADR-0122, ADR-0124 (conformance suite) and ADR-0125 (parity policy)

**What is decided.** ADR-0001 chose one repository, and ADR-0103 proposes one top-level folder per application. This record decides where two more backends live, where the artifacts that belong to no backend live, what every backend's process must look like from outside, how the tasks and CI choose a backend, and how a project started from the scaffold keeps only one.

The Nest.js and Rust specs this record mentions are proposed separately, as are two records it cites: ADR-0109 (mobile tests) and ADR-0111 (API compatibility with installed applications).

| Option | Pros | Cons |
| --- | --- | --- |
| **Sibling folders: `backend/` stays FastAPI, `backend-nest/`, `backend-rust/`; a `contract/` folder for what every backend must respect and a `conformance/` project that tests it; one process interface; a `BACKEND` setting chooses which one the tasks and the stacks run (chosen)** | Nothing moves: every path of the existing records stays true (the reasoning of ADR-0103); keeping one backend is deleting two folders; the contract has a home that survives the deletion of any backend | `backend/` is no longer "the only backend"; the root grows again |
| `backends/fastapi`, `backends/nest`, `backends/rust` (or `backend/` renamed `backend-fastapi/`) | Parallel names, a shorter root | Moves `backend/`: every record, the instructions, the CI plan and the image build change, for a tidier listing |
| One repository per backend, and one for the contract and the clients (or a generator that writes the chosen backend) | A derived project receives only what it uses; each backend has its own release rhythm | A change of contract becomes several pull requests in order, the drift ADR-0001 refused; the contract, the schema, the suite and the client become versioned dependencies between repositories; project generation was already dropped (the retired ADR-0002) |
| One long-lived branch per backend | No folder to add | Three histories to merge forever; a contract change never lands atomically |
| The full operations command line (the catalog of ADR-0074) required of every backend | `docs/operations.md` written once, command by command | The least valuable code to write three times: the operator API of the backoffice already exposes the same operations and is tested on every backend |

**Justification.** The reason of ADR-0001 grows with each application: the contract now has three clients and three implementations, and the pull request that changes it should show every one of them. The folder names follow ADR-0103's rule that a rename must buy a check, and here it buys none. A backend is replaceable only if what surrounds it does not change: that is the process interface.

**The tree** (additions only).

```
.
├── backend/                 # FastAPI, unchanged; "backend" alone keeps meaning this one in existing records
├── backend-nest/            # Nest.js; its own AGENTS.md; conformance-gaps.toml
├── backend-rust/            # Rust (a Cargo workspace, crate `auth` inside); its own AGENTS.md; conformance-gaps.toml
├── packages/
│   ├── auth/                    # authentication module, Python (unchanged)
│   ├── auth-nest/               # authentication module, TypeScript
│   ├── api-client/              # generated from contract/openapi.json
│   └── operator-api-client/     # generated from contract/openapi-operator.json
├── contract/                # what every backend must respect; belongs to no backend
│   ├── openapi.json             # public API document (ADR-0120)
│   ├── openapi-operator.json    # operator API document (ADR-0190)
│   ├── releases/                # schemas kept per released application version (ADR-0111)
│   ├── problem-codes.json       # public error codes, validation codes included (ADR-0120)
│   ├── behavior-cases.md        # rules OpenAPI cannot express: CONF- and CASE- identifiers (ADR-0124)
│   ├── stored-formats.md        # stored formats to the byte (ADR-0122)
│   ├── auth-vectors.json        # test vectors of the stored formats (ADR-0122)
│   ├── schema.sql               # the database schema snapshot (ADR-0121)
│   ├── schema-exclusions/       # <backend>.txt: bookkeeping and job-engine objects
│   ├── settings.md              # environment variables: names, types, defaults
│   ├── commands.md              # the required command line set
│   ├── conformance.env          # test settings every backend honors under the suite
│   └── emails/                  # .po catalogs and, per email, identifiers, named values, link form
├── conformance/             # the black-box suite: TypeScript, Vitest, member of the pnpm workspace (ADR-0124)
├── e2e/                     # Playwright; shares the stack helpers with conformance/
├── docs/
│   └── backends.md              # parity table per backend, generated from the gap files (ADR-0125)
└── infra/
    └── docker/              # one Dockerfile per backend
```

**Rules.**

1. **One process interface for every backend.** Each backend's image:
   - provides the same executable name (fixed once in `contract/commands.md` by CTR-S3, from the FastAPI image; the suite and the stacks call commands in the backend's container, so the name must not depend on the backend) and the same process commands: `serve`, `worker`, `migrate`, and the second entry point for the backoffice (ADR-0114). `serve` and `worker` are in `contract/commands.md` under the label "process commands", distinct from the required set of rule 2;
   - reads the same environment variables, with the same names, types and defaults. The list is `contract/settings.md`; a shared setting never carries a framework word; a setting only one backend reads (a pool option) carries that backend's prefix. `.env.example`, the Compose files and the end-to-end stack are shared, and the conformance stack starts every backend from the same environment file, which proves the names. A test in each backend compares its settings with the list;
   - answers `/healthz` and `/readyz`, and stops on `SIGTERM` in the order of ADR-0080;
   - runs as process 1 in exec form with an unprivileged account (ADR-0100);
   - writes JSON logs with the same keys: `request_id`, `trace_id`, `span_id`, level, message, timestamp (ADR-0050), and reads the standard `OTEL_*` variables;
   - serves the built web application with the rules of ADR-0082 and ADR-0099 (cache headers, a real `404` for a missing file, the fallback, the security header values), tested by the conformance suite. `/docs` and `/redoc` are FastAPI's pages; a backend without them simply has none.
2. **The command line: a required set, not the full catalog.** FastAPI keeps its full Typer catalog (ADR-0074). Nest.js and Rust need only the set of `contract/commands.md`, which gives for each command its name, arguments, exit codes and `--json` shape: `migrate`, `seed`, the configuration check, diagnostics, create the first operator (`operators create`), reset an operator's access (`operators reset`), set maintenance, run a periodic task now, the Argon2 benchmark. One more command, `operators totp-code`, exists only under the conformance settings or in development (ADR-0124). These are what must work when the web is down, or before any operator exists, and what the stacks and the conformance suite call. Everything else is done through the operator API (ADR-0190), which is the complete operations surface and is part of the contract. *(Read through BKO-D43 of the [BKO spec](../specs/BKO-backoffice.md): production refuses the fixed secret, so `contract/conformance.env` never holds it, a `development` process of the stack does.)*
3. **Jobs seen from outside the engine.** Any API, command or screen that shows a job uses the statuses `pending`, `running`, `succeeded`, `failed`, `canceled` (ADR-0052's words plus `canceled`, which ADR-0074 already uses). `stalled` is not a status: it is a boolean on a running job whose worker is gone. A job identifier is opaque text (Procrastinate uses integers; other engines use UUIDs). So a job seen from outside has at least the fields `status`, `stalled`, `created_at` and `id`, written in `contract/behavior-cases.md`; a surface may add its own (the operator API does). Each backend maps its engine's words to these; the engine's tables are private (ADR-0121).
4. **Email texts exist once.** The texts are gettext `.po` catalogs in `contract/emails/`, read by every backend (Babel in Python, `gettext-parser` in Node, a gettext crate in Rust); beside them, per email, its message identifiers, named values and the exact form of its link. Texts use named values only, no logic. The layout template is per backend (Jinja, React Email, MiniJinja). The conformance suite checks, per email: the recipient, the language, the subject and the link.
5. **`BACKEND` chooses.** One setting (`fastapi` by default, in `.env.example`; values `fastapi`, `nest`, `rust`) read by `mise.toml` and the Compose files (by `mise.toml` alone, which builds the image the Compose files run: decision CTR-D25 of the spec CTR). `mise run dev`, `migrate`, `seed`, `conformance`, `build:image` and `e2e` act on the chosen backend; the end-to-end stack takes the image of the chosen backend. The existing task names keep their meaning; tasks that exist per backend take a suffix (`test:nest`, `lint:rust`): task names are `<task>:<backend>` and CI job names `<job> (<backend>)` (`lint (nest)`, `conformance (rust)`), with the backends named `nest` and `rust`. It arrives with the second backend, not before.
6. **`mise run setup` installs the chosen backend only.** The toolchains of the others are installed by `setup:nest` and `setup:rust`, as ADR-0102 does for the mobile application.
7. **Backends never import each other,** and nothing in `contract/` or `conformance/` imports a backend. The suite knows an address, not a folder.
8. **CI: which tests run against which backend.**
   - *Every pull request:* for each backend the change touches, its own lint, type and unit jobs, the document and client comparison (ADR-0120), the schema comparison (ADR-0121), the conformance suite (ADR-0124) and the image build. A change in `contract/` or `conformance/` touches every backend and every client. The change-detection script gets one rule per backend folder; all jobs are in the aggregate check (ADR-0037).
   - *Merge queue:* the full Playwright suite (web and backoffice, ADR-0034) and the mobile flows (ADR-0109) on the reference backend; **one smoke journey** on each other backend (sign up, sign in, one item; one operator sign-in).
   - *Nightly:* the full Playwright suite on each other backend, non-blocking, reported; the fuzzing run of ADR-0124.
   The equality of the backends is the conformance suite's job, on every pull request; the browser tests prove the applications, once.
9. **The same security checks per language** (ADR-0078): CodeQL gains each language with its first folder (ADR-0095), OSV-Scanner reads each lockfile, Renovate follows each manifest, Trivy scans each image. A linter with security rules is named in each backend's spec, as Ruff `S` is for Python. License additions (ADR-0094) arrive with each backend's first lockfile, as dated amendments.
10. **Keeping one backend.** `docs/starting-a-project.md` gives the steps: choose the backend; delete the other backend folders, their authentication modules, Dockerfiles, CI jobs, mise tasks and Renovate rules; set `BACKEND`; run the checks. From that day the kept backend generates `contract/openapi.json`, `contract/openapi-operator.json` and `contract/schema.sql` (ADR-0120, ADR-0121), the comparison jobs and the gap files are gone, and the conformance suite stays as the project's API regression suite. The change-detection script and the tasks tolerate an absent backend folder; a test of `scripts/` removes each one in turn and checks the plan. A project that keeps Nest.js or Rust still has Python through `scripts/` only (the repository's own checks, a uv project); the suite needs none.
11. **Parity is stated, not assumed.** `docs/backends.md` shows, per backend, what it does not yet do, generated from the gap files; the README links to it. The policy is ADR-0125.

**Discussion.**

- **Is the Nest.js backend a member of the pnpm workspace** (ADR-0102)? Yes, with `packages/auth-nest/` and `conformance/`, listed by name. ADR-0102 gains its needs: a named catalog entry for TypeScript (so the backend may stay on TypeScript 6 while the applications move), `zod` 4 in the catalog, one allow-list for dependency build scripts. The cost is that a lockfile change starts every TypeScript job, and that image builds filter their install.
- **Build time.** ADR-0102 keeps no task cache because "nothing slow" exists. A Rust build is slow: the Rust spec says how its CI jobs cache compilation, and that record is where a cache enters the project.
- **Serving rules three times, or a proxy once.** A small proxy stage (Caddy) common to every image would write the rules of ADR-0082 once. Not taken: it changes ADR-0082, and the suite makes three implementations checkable. It becomes the better choice if the three drift.
- **Records.** Accepted records that name a Python tool are not rewritten. Each backend's spec carries a table from every Python-specific record to its own equivalent, and the index groups backend records by backend. A few records get a status-line note when the related record is accepted (listed in the spec CTR).
- **Email texts: other ways to share them.** Jinja templates shared by every backend in a root `emails/` folder, and Paraglide messages, were considered. Shared `.po` catalogs with a layout per backend were taken (rule 4): every language reads them, and no backend is tied to another's template engine.
- **Browser tests on the other backends: other schedules.** Running the other backends nightly only, and in the queue when their folder changes, was considered; so was the full end-to-end suite on every backend in the queue. Rule 8 takes one smoke journey per other backend in the queue.
- **How many backends are kept at parity** is the owner's call (ADR-0125): every contract feature is written once per backend, for as long as a backend is offered.

**What to do now, in the FastAPI project.** The first lines of `contract/settings.md` are created with the empty shell (tooling, health routes, the generated client, the production image). Job statuses, the email folder and the first lines of `contract/commands.md` are created with the first complete path: the job statuses with the task mechanism, the email folder with the first email, the first commands with sign-up and sign-in. No second backend folder and no `BACKEND` setting before the second backend starts. Detail in the spec CTR.

**Depends on:** ADR-0001, ADR-0034, ADR-0037, ADR-0050, ADR-0052, ADR-0074, ADR-0076, ADR-0078, ADR-0080, ADR-0082, ADR-0094, ADR-0095, ADR-0099, ADR-0100, ADR-0102, ADR-0103, ADR-0114, ADR-0120, ADR-0121, ADR-0122, ADR-0124, ADR-0125, ADR-0190.

## Sources

Checked on 2026-12-14.

- [RealWorld: many backends behind one specification and one test suite, each in its own folder or repository](https://github.com/realworld-apps/realworld)
- [The Twelve-Factor App, configuration in the environment](https://12factor.net/config)
- [mise, tasks and environment](https://mise.jdx.dev/tasks/) (2026.12.7)
- [GitHub CodeQL, supported languages](https://codeql.github.com/docs/codeql-overview/supported-languages-and-frameworks/) (Rust support not re-checked today)
- Email catalogs (versions read on [PyPI](https://pypi.org) and the [npm registry](https://registry.npmjs.org)): Babel 2.19, gettext-parser 10, gettext-rs 0.9. Not verified: plural handling from `.po` data in Rust.
- Not verified: that OSV-Scanner's license check covers `Cargo.lock` the same way as the other lockfiles.
