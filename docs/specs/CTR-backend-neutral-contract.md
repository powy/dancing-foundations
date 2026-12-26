# CTR: Backend-neutral contract

<!--
IDs: CTR-R1 requirements · CTR-D1 decisions · CTR-Q1 open questions · CTR-S1 slices.
Never renumber or reuse an ID.
Tests carry requirement IDs in exact form: it("CTR-R4: ...") in TypeScript, @pytest.mark.req("CTR-R4") in pytest.
-->

Scope: contract
Status: slices in progress

This spec is the one list of what the base (the FastAPI backend and the repository) must do so that a second backend and more frontends can exist. The mobile, Nest.js and Rust specs it names (`MOB`, `NEST`, `RUST`) are proposed separately and are not in the repository yet; the backoffice spec is [BKO](BKO-backoffice.md).

Words used. *Reference backend*: FastAPI, whose code produces the contract files. *Conformance suite*: black-box tests run against every backend (ADR-0124). *Gap*: something a backend does not do yet, declared with an end date (ADR-0125).

## Goal

Put everything a backend must respect into files that belong to no backend, in `contract/`, and prove the FastAPI backend against them with a suite any backend can run. After this spec:

- a Nest.js or Rust backend can be built against files and tests, without reading Python code;
- the web, mobile and backoffice clients are generated from committed files, not from a running backend;
- a derived project that keeps any one backend still owns its contract and its API regression suite.

The work is small if done while the base is being built (one file or one task per step of the base's work), and a rewrite if done later.

## Non-goals

- No second backend. No `backend-nest/` or `backend-rust/` folder is created by this spec.
- No change to an accepted decision of the base: FastAPI stays code-first, Alembic stays, the Python authentication package stays.
- No abstraction in the Python code "for other languages" (ADR-0072's refusal stays right).
- The contents of the mobile and operator contracts: the bearer routes, the version gate, `contract/releases/` (MOB spec), `contract/openapi-operator.json`, the operator tables and the TOTP formats (BKO spec). This spec reserves their names and places only.
- The choice of each backend's tools (NEST and RUST specs).
- A supported way to change backend on a database that has data (ADR-0121, rule 12).

## Requirements

### The folder and the API documents

- CTR-R1: A top-level folder `contract/` exists and belongs to no backend. Nothing in it imports backend code. Its file names are exactly these: `openapi.json`, `openapi-operator.json`, `releases/`, `problem-codes.json`, `behavior-cases.md`, `stored-formats.md`, `auth-vectors.json`, `schema.sql`, `schema-exclusions/<backend>.txt`, `settings.md`, `commands.md`, `conformance.env`, `emails/`. A `contract/README.md` says in one line what each file is and which task writes it.- CTR-R2: `contract/openapi.json` is committed: OpenAPI 3.1, keys sorted. `mise run generate:contract` writes it by importing the FastAPI application, with no database and no open port. CI fails when the committed file differs from what the code produces.- CTR-R3: The TypeScript client is generated from `contract/openapi.json`, never from a running backend: `mise run generate:client` takes the file as input.- CTR-R4: Every operation has an identifier `<resource>_<action>` (`items_list`, `auth_sign_in`), set by one written rule and one function given to FastAPI. No identifier is derived from a Python function name or a path. The rule is written in `contract/README.md`. A test refuses an identifier that does not match the rule.- CTR-R5: Every component (schema) name is an explicit contract name. No `-Input` or `-Output` suffix: a model is not used both as a request and as a response. FastAPI's default validation components do not appear in the document. A test refuses these generator artifacts. Renaming a component is a breaking change of the client.- CTR-R6: The canonical form of a nullable field is the committed file's: `anyOf` with a null type. Normalization rewrites `type: [..., "null"]` to it. One normalization script in `scripts/` brings any OpenAPI 3.1 document to the canonical form used for comparison: nullable form, sorted keys, free text removed (descriptions, summaries, examples, titles), extensions removed except `x-operator-*`. It has unit tests on both spellings of nullable.- CTR-R7: The names `contract/openapi-operator.json` (operator API), `contract/releases/` (schemas of released application versions), `packages/api-client` and `packages/operator-api-client` are reserved. `generate:contract`, `generate:client` and the freshness check take a list of documents, so the operator document is one more entry when the backoffice spec adds it.
### Error codes and validation

- CTR-R8: `contract/problem-codes.json` is the public code registry of ADR-0083 as data: for each code, its status, problem type, title and the JSON Schema of its parameters. Validation codes are included. The list is closed. The file is edited by hand and is the source; the FastAPI backend generates its typed constants from it. A test refuses a code used in code but not listed, and a code listed but declared by no operation.- CTR-R9: Validation codes are defined by the constraint (`string_too_long` for a maximum length), not by a Pydantic error type. The registry has codes for malformed JSON (`400`), an unsupported media type (`415`) and an unknown query parameter (`422`), which FastAPI answers by default today.- CTR-R10: The validation rules are written in `contract/behavior-cases.md` and proven by cases: `location` is the source then the field path (`["body", "title"]`); `errors` is unordered and compared as a set; a body with a shape error (wrong JSON type, missing required field, unknown field, malformed JSON) carries at least one entry; a well-shaped body lists every violated constraint. `conformance/errors/` holds the table of invalid inputs and their expected codes; it sends one fault at a time for shape errors.
### Behavior cases

- CTR-R11: `contract/behavior-cases.md` lists the rules OpenAPI cannot express, each with an identifier that is never renumbered: `CONF-<AREA>-NNN` when the conformance suite proves it, `CASE-<AREA>-NNN` when HTTP cannot see it. The areas are the closed list of ADR-0124 (rule 5); a check refuses an identifier with another area. Each line has one sentence stating the guarantee and the record or the required proof it comes from; a `CASE-` also says why it cannot be black-box. It covers at least: cookie names and attributes per environment; the CSRF header and Origin rule; the request-identifier header and its accepted format; the `ETag` form; idempotency rules; cursor rules (the refusal behavior only); the order of checks (rate limit before hashing, permission before a stored response); which answers must be indistinguishable; for each flow, which email is sent, to whom, in which language, with which link.- CTR-R12: The file states which values are opaque and private to a backend: the content of a cursor, an `ETag`, the fingerprint of an idempotent request, the rate-limit key. Only their behavior is contract.- CTR-R13: Each `CASE-` has one passing test in the FastAPI backend or the Python authentication package, carrying `@pytest.mark.req("CASE-…")`. A check of `scripts/` reads the test report (JUnit XML) and fails when a `CASE-` of the list has no passing test. The check takes the backend as a parameter, so it serves the other backends later.
### Stored formats and vectors

- CTR-R14: `contract/stored-formats.md` states, to the byte, what is written in shared columns: how a session or single-use token is generated, encoded and hashed, and the column type that holds it; the PHC string of a password and the names of the Argon2 settings; the email normalization rule as steps with examples; identifiers (UUIDv7) and instants (six fractional digits); the values of every status column; the shapes of JSONB documents (account settings, outbox); the audit and authentication event codes with their allowed fields. The rate-limit key is not in this file: its construction is private to a backend (CTR-R12).- CTR-R15: `contract/auth-vectors.json` holds test vectors made by the reference: passwords with their PHC strings, tokens with their stored hash, addresses with their normalized form. A unit test of the Python authentication package reads the file and passes.
### Database schema

- CTR-R16: One naming convention for constraints and indexes is written (in `docs/conventions.md`) and set in the SQLAlchemy metadata, so no tool invents a name. A test fails on a constraint or index whose name does not follow it.- CTR-R17: `mise run generate:schema` migrates an empty database with the reference backend as the owner role, on the pinned PostgreSQL version, and writes `contract/schema.sql`: `pg_dump --schema-only`, normalized by a script of `scripts/` (statements sorted, comments, owner lines and session settings removed (CTR-D29), private objects removed). CI fails when the committed file is stale. Running the task twice gives the same bytes.- CTR-R18: `contract/schema-exclusions/fastapi.txt` lists the objects private to the FastAPI backend: Alembic's bookkeeping tables and Procrastinate's objects, nothing else. A test fails when the file names an object that is not one of these two kinds. The project identity table of ADR-0080 is in the contract schema.
### Process interface: settings, commands, logs, jobs

- CTR-R19: `contract/settings.md` lists every environment variable the backend reads: name, type, default, meaning. A shared setting never carries a framework word (no `UVICORN_`, `FASTAPI_`, `SQLALCHEMY_`); a setting only one backend reads carries that backend's prefix (ADR-0123, rule 1). A test compares the list with the settings model in both directions.- CTR-R20: The required keys of a JSON log line are written in `contract/settings.md` (`request_id`, `trace_id`, `span_id`, level, message, timestamp) and a test of the backend checks a real log line against them.- CTR-R21: `contract/commands.md` gives the required command set: for each command, its name, arguments, exit codes and `--json` shape. It also gives the executable name every image exposes: CTR-S3 fixes it once, as the name the FastAPI image already uses (ADR-0074; CTR-Q14), and every other image exposes that name. `serve` and `worker` are in the file under their own label, "process commands": they are the process interface of ADR-0123 (rule 1), distinct from the required command set. The required set: `migrate`, `seed`, configuration check, diagnostics, `operators create` (create the first operator), `operators reset` (reset an operator's access), set maintenance, run a periodic task now, Argon2 benchmark; and `operators totp-code`, which exists only in development and tests (BKO-D43). The operator commands are named here and built by the BKO spec. The file grows as the base builds each command; a test compares it with the FastAPI command line.- CTR-R22: Wherever a job is shown outside the engine (a command's output, later a route), its status is one of `pending`, `running`, `succeeded`, `failed`, `canceled`; `stalled` is a boolean on a running job; its identifier is opaque text. The shape is written in `contract/behavior-cases.md`: a job has at least the fields `status`, `stalled`, `created_at`, `id`; a surface may add its own (the operator API does). The mapping from Procrastinate's words is one function, with a unit test.
### Emails

- CTR-R23: Email texts are gettext `.po` catalogs in `contract/emails/`, not inside `backend/`. Texts use named values only, no logic. Beside the catalogs, one description per email gives its message identifiers, its named values and the exact form of its link. The layout templates stay in the backend. The `.po` check of ADR-0076 reads the new folder.
### Conformance suite

- CTR-R24: `conformance/` is a TypeScript project run by Vitest, a member of the pnpm workspace. It calls the API through the generated client, and plain `fetch` for malformed input. It receives addresses only (application, mail catcher, mock identity provider, later the backoffice) and, for the process-level cases, the container engine's socket (ADR-0216), and runs the required commands of `contract/commands.md` in the backend's container. It opens no database connection and imports no backend code; a boundary rule checks the import.- CTR-R25: The suite runs against the production image on the end-to-end stack. The stack takes the backend image as a parameter. `contract/conformance.env` holds the test settings (lifetimes of seconds, small rate-limit windows, every release flag on; later, with the MOB spec, the bearer routes on; later, with the BKO spec, the fixed TOTP secret accepted for the operator the suite creates, outside this file: BKO-D43) and the stack starts the backend from it. A start-up check refuses a conformance-only setting in production. `mise run conformance` starts the stack and runs the suite.- CTR-R26: One request wrapper validates every response against `contract/openapi.json`: declared status, body valid for its schema, errors as `application/problem+json` with a listed code.- CTR-R27: First cases, each with a `CONF-` identifier at the start of its title: the error format and the validation table (CTR-R10); `GET /api/config`; `/healthz` and `/readyz`; the serving rules and security header values of ADR-0082 and ADR-0099; sign-up, completion, sign-in and sign-out with the cookie and CSRF contract, reading the email in the mail catcher and checking recipient, language, subject and link form.- CTR-R28: The HTTP-observable part of the security suite of ADR-0046 is written in `conformance/auth/`, not in pytest: revocation and "sign out everywhere", rotation, idle and absolute expiry with the short lifetimes, CSRF on every unsafe cookie request, a cookie with a bogus bearer header, single-use tokens under concurrency, equal answers for a known and an unknown account, rate limits across two processes, the OIDC refusals against the mock provider, cookie attributes, no token in any response but the one that issues it. What HTTP cannot see stays in the package's tests with `CASE-AUTH-` identifiers. `conformance/auth/` can run alone against the package's consumer application (ADR-0073).- CTR-R29: Generic tests read `contract/openapi.json`: the non-member test walks every `/api/orgs/{organization_id}/…` route (ADR-0054); another checks that every declared error status of every route is a problem document with a listed code. A new route is covered without a new test.- CTR-R30: Process-level cases are in `conformance/process/`, through the stack helper shared with `e2e/`: on stop, `/readyz` fails before connections are refused and an open request completes; the backend refuses a database that is behind or belongs to another project.- CTR-R31: Standing rule, written in `AGENTS.md` and `docs/implementation-checklist.md`: a pull request that adds or changes a route adds or changes its `CONF-` cases in the same pull request; a behavior observable from outside is tested in `conformance/`, not a second time in `backend/tests/`. Every mobile or operator addition has a `CONF-` case, or a `CASE-` case where HTTP cannot see it (span attributes, a token absent from logs, a start-up refusal caused by a setting). On a backend with no operator module yet, the cases that need the operator helpers are declared gaps until its operator slice.- CTR-R32: Schemathesis runs from its container against the stack with the committed document, as a separate non-blocking job (nightly, and on changes to `contract/`), asserting no `5xx` and responses valid for the document.
### CI and tasks

- CTR-R33: The change-detection script has a rule for `contract/` and for `conformance/`: a change there runs the conformance job and the jobs of every client. With one backend that is one conformance job; the rule is written so that more backends are more entries.- CTR-R34: With the second backend, not before: a `BACKEND` setting (`fastapi` by default; `nest`, `rust`) read by `mise.toml` and the Compose files (by `mise.toml` alone: CTR-D25); `dev`, `migrate`, `seed`, `conformance`, `build:image` and `e2e` act on the chosen backend; per-backend tasks take a suffix (`test:nest`). The change-detection script and the tasks tolerate an absent backend folder; a test removes each backend folder in turn and checks the plan.- CTR-R35: With the second backend: the comparison of ADR-0120 (normalize both documents; two blocking gates: the generated client identical, and no `oasdiff` difference) and the schema compare job of ADR-0121, one of each per non-reference backend.- CTR-R36: With the second backend: the gap file reader. Before both document gates (identical client and oasdiff), the operations listed in a backend's gap file are left out on both sides. The document comparison, the schema comparison, the conformance run and the `CASE-` check each read `backend-<name>/conformance-gaps.toml`, skip what is declared, and fail on an undeclared difference or an expired date. `docs/backends.md` is generated from the gap files and checked for freshness.- CTR-R37: With the second backend: the test selection of ADR-0123. Pull request: own tests, comparisons and conformance for the backends the change touches. Merge queue: full Playwright (web and backoffice) and the mobile Maestro flows on the reference, one smoke journey per other backend (sign up, sign in, one item; one operator sign-in). Nightly: full Playwright on each other backend, non-blocking.- CTR-R38: `docs/starting-a-project.md` gains the step "keep one backend": what to delete, set `BACKEND`, the kept backend generates `contract/openapi.json`, `contract/openapi-operator.json` and `contract/schema.sql`, the comparison jobs go, the suite stays.
### Records

- CTR-R39: Text corrections, as status-line notes, when the related record is accepted: ADR-0029 "defined once in Pydantic" reads "the committed document, produced by the FastAPI backend"; ADR-0001 "with only two applications" points to ADR-0102 and ADR-0123; ADR-0035's sample tasks read `BACKEND` and the workspace; ADR-0046 names the two parts of the security suite; ADR-0072, ADR-0046 and ADR-0073 say the boundary is the same for each language's module; ADR-0053 and ADR-0080 say "the job engine" and "the migration tool's recorded versions" where the rule is engine-neutral; ADR-0083 says the registry is `contract/problem-codes.json`; ADR-0076 says the email catalogs are in `contract/emails/`. No decision changes.
## Constraints

- No accepted record is reversed. Records touched get a note (CTR-R39), not a rewrite.
- Each slice lands with the step of the base's work that first needs it. Nothing is built ahead of its first use (the rule that already cut the empty shell).
- Vocabulary of ADR-0090: *account*, never *user*; US English.
- `conformance/` uses only public addresses and the required commands. If a case seems to need the database, it is a `CASE-`.
- Tool versions are pinned in `mise.toml` (PostgreSQL client for `pg_dump`, later `oasdiff`), taken from current documentation when the slice is built.
- The client generator (`@hey-api/openapi-ts`) looks stalled (no commit since 2026-09-30). It stays isolated in `packages/api-client`; its activity is re-checked in CTR-S1.
- The empty shell (tooling, health routes, the generated client, the production image) was built before this spec. CTR-S1 and CTR-S2 are the first pull requests of the work that follows it (CTR-Q6).

## Open questions

| ID | Question | Default assumption | If wrong | Answer | Why |
|---|---|---|---|---|---|
| CTR-Q1 | Parity policy (owner, P1): dated gaps, or every backend green in the same pull request? | Dated gaps; the reference never waits (ADR-0125) | CTR-R36 shrinks to "no gap file"; every API change in the scaffold waits for three implementations | | |
| CTR-Q2 | Migrations (owner, P1): per-backend tools compared with `contract/schema.sql`, or one shared SQL history run by dbmate for all? | Per backend (ADR-0121) | CTR-R16 stays; CTR-R17 and CTR-R18 are replaced by the SQL files themselves; Alembic leaves the base and six records reopen | Per backend (owner, 2026-12-15) | A project runs one backend, chosen among the options: two backends never share a database, so each keeps its own tool and the snapshot proves they build the same schema |
| CTR-Q3 | Are three backends meant to stay at parity for good, or are Nest.js and Rust "offered when green" (owner)? | Offered when green: parity is promised only where `docs/backends.md` shows it | Gap dates become "today" for every backend; the cost per feature is three implementations, always | | |
| CTR-Q4 | Do you accept these additions inside the base's early work now (right after the empty shell, in the first complete path, and while accounts are completed), before any second backend is decided? | Yes: each is one file or one task while the API is small | Doing it later means renaming every client function in three applications, renaming constraints by migration on every project, and rewriting test fixtures | | |
| CTR-Q5 | The conformance suite in TypeScript with Vitest (ADR-0124), not Python with pytest? | Yes | A move to Python is a rewrite of the suite; cheap only before CTR-S5 | Yes (owner, 2026-12-15) | Every project has the TypeScript frontends whatever its backend, so the suite needs no other language, and it reuses the generated client |
| CTR-Q6 | Was the empty shell of the base (tooling, health routes, the generated client, the production image) already built when this spec starts? | Unknown; if yes, CTR-S1 and CTR-S2 open the work that follows it | None: only the order changes | Yes: the empty shell was built before this spec. CTR-S1 and CTR-S2 are the first slices of the work that follows it | The state of the repository |
| CTR-Q7 | May the suite read shared tables with a read-only role? | No: black-box only; such assertions are `CASE-` cases in each backend | A read-only role and a connection string join the suite's inputs; some `CASE-` become `CONF-` | | |
| CTR-Q8 | The rate-limit key: the same bytes in every backend with a vector, or private? | Private; only the table, the statement, the limits and what is counted are shared | One more section in `contract/stored-formats.md` and one more vector | Private (2026-12-14; a default the owner may change) | Counters are short-lived |
| CTR-Q9 | Is the document generated by a non-reference backend committed? | No: it is a build output (`backend-<name>/openapi.generated.json` and `backend-<name>/openapi-operator.generated.json`, ignored by git); only `contract/` holds committed documents | One more committed file and freshness check per backend | | |
| CTR-Q10 | Which way does the code registry flow: `contract/problem-codes.json` edited by hand and the Python constants generated from it, or the reverse? | The file is the source | If the Python registry stays the source, a derived Nest.js or Rust project has no source: the file must be the source there anyway | | |
| CTR-Q11 | Keep `@hey-api/openapi-ts`, on which the comparison gate depends? | Keep, isolated; re-check in CTR-S1; Orval is the candidate | Replace it in CTR-S1, before three clients depend on it | | |
| CTR-Q12 | Is normalized `pg_dump` output equal for two databases built by two tools? | Yes; proven in CTR-S13 | The snapshot is produced by a script reading the catalogs (ADR-0121, rule 1); the file name stays | Yes: CTR-D29 (by: agent, to confirm) | |
| CTR-Q13 | In-house authentication written once per backend (ADR-0122), or one shared identity server, which reopens ADR-0017 (owner)? | In-house, one shared suite | CTR-R14, CTR-R15 and CTR-R28 shrink to what an identity server leaves to the application; the `/api/auth/` contract changes for every client | In-house, in each backend (owner, 2026-12-15) | A project runs one backend, so a shared server's main gain, sign-in shared by backends running together, does not apply; the in-house path is the one the accepted records describe |
| CTR-Q14 | The executable name every image exposes | The name the FastAPI image already uses (ADR-0074), written in `contract/commands.md` | A rename in the Dockerfiles and the stacks | | |
| CTR-Q15 | The shutdown proof exists in pytest since the empty shell (the gate of every uvicorn upgrade). Keep it beside `conformance/process/`? | Yes: the one accepted duplicate, because it is the fast local gate of ADR-0087 | Remove the pytest one once the conformance case exists | | |
| CTR-Q16 | Is the catalog format `.po` for every backend (CTR-D12), given that plural handling from `.po` data in Rust was not verified? | Yes | Flat JSON catalogs with named placeholders and a small loader per backend | | |

## Decisions

Priority: **P1** hard or expensive to change later; **P2** a real choice with a clear recommendation; **P3** almost made, for confirmation.

- CTR-D1 (by: agent, P1): the contract is committed files in `contract/`, produced by the reference backend; clients are generated from the files. Why: the contract must survive the deletion of any backend, and a change must be a diff in review. ADR: ADR-0120
- CTR-D2 (by: agent, P1): every backend generates its document; after one normalization step, two blocking gates: the generated TypeScript client is identical, and `oasdiff` reports no difference. Why: a derived project must be able to produce its contract; identical clients is what "frontends work unchanged" means; a client does not show status codes, response headers or constraints. ADR: ADR-0120
- CTR-D3 (by: agent, P1): operation identifiers `<resource>_<action>` and explicit component names, set now. Why: client function and type names come from them; renaming later breaks three clients. ADR: ADR-0120
- CTR-D4 (by: agent, P1): the conformance suite is TypeScript with Vitest in `conformance/`, black-box, against the production image. Why: the TypeScript toolchain is the one every derived project keeps. ADR: ADR-0124
- CTR-D5 (by: agent, P1): two identifier families, `CONF-` and `CASE-`, in one file, with a coverage check for `CASE-`. Why: what HTTP cannot see must still be listed and counted in every backend. ADR: ADR-0124
- CTR-D6 (by: agent, P1): the schema contract is `contract/schema.sql`, a normalized `pg_dump`; each backend migrates with its own tool; one naming convention. Why: no change to the base; one tool per database. ADR: ADR-0121
- CTR-D7 (by: agent, P1): stored formats of durable values are shared and proven by vectors; changing backend on live data is not a supported feature. Why: sharing formats is cheap now and impossible to add later. ADR: ADR-0121, ADR-0122, ADR-0125
- CTR-D8 (by: agent, P1): the reference never waits; other backends declare dated gaps. Why: the base is still being built. ADR: ADR-0125
- CTR-D9 (by: agent, P1): one process interface (settings names, required commands, health, shutdown, log keys), written in `contract/settings.md` and `contract/commands.md`; `BACKEND` selects. Why: a backend is replaceable only if what surrounds it does not change. ADR: ADR-0123
- CTR-D10 (by: agent, P2): the code registry is a hand-edited data file and each backend generates its constants. Why: a registry in one language cannot be shared (CTR-Q10). ADR: ADR-0120
- CTR-D11 (by: agent, P2): validation promises less than FastAPI does: at least one error for a shape error, all for constraint errors; codes by constraint. Why: serde stops at the first shape error; parity with Pydantic's full list is costly and no client needs it. ADR: ADR-0120
- CTR-D12 (by: agent, P2): email texts are shared `.po` catalogs in `contract/emails/`; layouts per backend. Why: `.po` is the one catalog format with a released library in Python, Node and Rust. ADR: ADR-0123
- CTR-D13 (by: agent, P2): the required command set, not the full catalog, for other backends; FastAPI keeps its catalog. Why: the operator API is the complete operations surface. ADR: ADR-0123
- CTR-D14 (by: agent, P2): job statuses `pending`, `running`, `succeeded`, `failed`, `canceled`; `stalled` a boolean; opaque identifier. Why: engines differ; what is shown must not. ADR: ADR-0123
- CTR-D15 (by: agent, P2): the suite never reads the database. Why: ADR-0124 says black-box and gives helpers for the main need; a database connection would tie the suite to a schema detail (CTR-Q7). ADR: ADR-0124
- CTR-D16 (by: agent, P2): the rate-limit key construction is private to a backend and is not a stored format. Why: a counter lives one window and nothing else reads it (CTR-Q8). ADR: ADR-0122
- CTR-D17 (by: agent, P2): a non-reference backend's generated document is a build output, not committed. Why: one committed contract; three committed copies invite reading the wrong one (CTR-Q9). ADR: ADR-0120
- CTR-D18 (by: agent, P2): fuzzing (Schemathesis) is a separate non-blocking job. Why: slow, sometimes noisy; a net, not a gate. ADR: ADR-0124
- CTR-D19 (by: agent, P2): the client generator is kept and re-checked in CTR-S1. Why: no abandonment notice; a replacement now is unforced. ADR: none
- CTR-D20 (by: agent, P3): the nullable form of the reference is canonical; the normalization script arrives with the comparison gate, not before. Why: nothing to compare until a second generator exists. ADR: ADR-0120
- CTR-D21 (by: agent, P3): the end-to-end stack takes the image as a parameter from CTR-S5; the `BACKEND` setting and suffixed tasks wait for the second backend. Why: the first is one variable; the second is unused structure until then. ADR: ADR-0123
- CTR-D22 (by: agent, P3): text corrections on accepted records are status-line notes. Why: the register's rule; a superseding record per sentence is too heavy. ADR: none
- CTR-D23 (by: agent, P3): identifiers stay generated by the application (UUIDv7 from one helper per language), not by a column default. Why: no change to ADR-0084; the schema carries no generator. ADR: ADR-0121
- CTR-D24 (by: agent, P3): the shutdown test stays in pytest as well as in `conformance/process/`. Why: it is the local gate of every uvicorn upgrade (CTR-Q15). ADR: ADR-0124
- CTR-D25 (by: agent, P3, from S13): the Compose files do not read `BACKEND`; `mise run build:image` builds the chosen backend under the one name `IMAGE` gives, and the stacks run that name. Why: `e2e` and `conformance` always build first, so the stack already runs the chosen backend, and a second variable could contradict `IMAGE`. Changes CTR-R34 and rule 5 of the record. ADR: ADR-0123
- CTR-D26 (by: agent, P3, from S13): the document comparison has no CI job until a second backend exists; its tests run the real generator and the real `oasdiff` on documents that stand in for one, in the `unit` job. Each backend adds its `contract-compare (<backend>)` job, which generates its document then runs the comparison. Why: a job with nothing to compare would pass whatever the code does. ADR: ADR-0123
- CTR-D27 (by: agent, P3, from S13): two documents that still differ once normalized fail the comparison, even when the client is identical and `oasdiff` reports nothing. The normalization also sorts the `required` fields of a schema and the `parameters` of an operation, whose order says nothing. Why: both tools are blind to some differences (`explode` of a response header, the order of an enumeration in a header), and the only accepted differences are those the normalization removes. ADR: ADR-0120
- CTR-D28 (by: agent, P3, from S13): the schema comparison has no CI job of its own until a second backend exists, as the document comparison (CTR-D26). Its tests run in the `database` job, on the real server, with a stand-in backend whose migration is plain SQL. Each backend adds its entry to `BACKENDS` and its `schema-compare (<backend>)` job. Why: a job with nothing to compare would pass whatever the code does. ADR: ADR-0121, ADR-0123
- CTR-D29 (by: agent, P2, from S13): `pg_dump` stays the source of the snapshot (CTR-Q12); the script that reads the catalogs is not needed. The SQL of the reference's revisions, run by dbmate as two series, gave the same normalized dump as Alembic, up, down and up again, once the session settings `pg_dump` writes before its first table were removed. The order of a table's columns is compared: a backend adds columns in the reference's order. ADR: ADR-0121
- CTR-D30 (by: agent, P2, from S13): a gap file is a list of `[[gaps]]` entries, each with exactly one of `case`, `operation` or `table`, a `reason`, and `expires`, the first day it no longer holds; an unknown key or an incomplete entry refuses the whole file. With an operation go the components only it used; with a table, what cannot exist without it, foreign keys of other tables included. Why: a misspelled entry must not be ignored in silence, and a backend cannot hold what depends on something it has not built. ADR: ADR-0125
- CTR-D31 (by: agent, P2, from S13): an expired gap fails the four checks of its backend, never `mise run lint`, which checks the form of the files, their names and the freshness of `docs/backends.md`. Why: `lint` runs on every pull request, and the reference never waits. ADR: ADR-0125
- CTR-D32 (by: agent, P3, from S13): `docs/backends.md` is written by hand, except the parity table between its two markers. Why: the record gives the page the closed list of accepted differences too, which no gap file holds. ADR: ADR-0125

## Rejected alternatives

- Contract-first (hand-written OpenAPI or TypeSpec) for all backends: rejected because it reopens ADR-0006 and ADR-0029; kept as the option to reopen if generator equality proves too costly (ADR-0120).
- `oasdiff` alone as the gate, a backend allowed to serve the committed file: rejected because a derived project must be able to generate its contract (ADR-0120).
- The suite in Python (pytest, httpx) in `contract/conformance/`: rejected because a Nest.js-only or Rust-only project would keep Python for tests only (ADR-0124).
- The suite on Playwright's runner: rejected because no browser is involved and Vitest is already the TypeScript unit runner.
- Hurl: rejected because the suite needs concurrency, loops over the document, and reading an email then following its link.
- Schema snapshot as JSON read from the catalogs: rejected as the default because `pg_dump` ships with PostgreSQL and SQL is easier to review; kept as the fallback (CTR-Q12).
- One shared SQL migration history for all backends: rejected as the default because it replaces Alembic; it is the owner's alternative (CTR-Q2).
- `docs/authentication-contract.md`, `contract/encodings.md`, `contract/configuration.md`, `.env.example` as the settings contract, `docs/operations.md` as the commands contract, a root `emails/` folder, `contract/proofs.md`: rejected names; CTR-R1 gives one name each.
- Shared email layout templates, or per-backend email messages: rejected for shared texts with per-backend layouts (CTR-D12).
- Strict parity in the same pull request, or a release flag kept off until every backend follows: rejected because the reference would wait (ADR-0125).
- Doing all of this when the second backend starts: rejected because names and conventions set late are breaking changes (CTR-Q4).
- A new `docs/backend-rules.md` restating every Python-specific record: rejected; each backend's spec carries its own table.

## Slices

Feature flag: none — each slice adds files, tasks and tests; no slice changes what the application does for a client, except the validation codes of CTR-S4, which land before the first route.

| Slice | Lands with | Behavior | Requirements | Safe on main | PR | Report | Status |
|---|---|---|---|---|---|---|---|
| CTR-S1 | First after the empty shell, on its generated client | `contract/` and its README; `contract/openapi.json` committed and fresh; the client generated from the file; the operation identifier rule and component name tests; the change-detection rule for `contract/`; reserved names; generator re-check | CTR-R1 to R5, R7, R33 | usable alone | #88 | [report](../reports/CTR/S1_2026-12-15-0920Z_none_contract-openapi.md) | merged |
| CTR-S2 | First after the empty shell, on its settings and JSON logs | `contract/settings.md` with its two-way test; the log keys and their test | CTR-R19, R20 | usable alone | #90 | [report](../reports/CTR/S2_2026-12-15-1454Z_none_contract-settings.md) | merged |
| CTR-S3 | With the task mechanism (the first step of the first complete path) | `contract/behavior-cases.md` created with the first `CASE-` entries (rollback leaves no job, commit leaves one, a killed worker's job is retried, a failing commit gives an error, no transaction during an external call); the `req` marker on those tests; the coverage check; the job status mapping; in `contract/commands.md`: the executable name every image exposes (the FastAPI image's), the process commands `serve` and `worker`, and `migrate` | CTR-R11 (start), R13, R21 (start), R22 | usable alone | #91 | [report](../reports/CTR/S3_2026-12-15-1506Z_none_contract-behavior-cases.md) | merged |
| CTR-S4 | With the error format, before the first route | `contract/problem-codes.json` and the generated constants; codes by constraint; the three new codes; the validation rules written | CTR-R8, R9, R10 (rules), R12 | usable alone | #92 | [report](../reports/CTR/S4_2026-12-15-1526Z_none_contract-problem-codes.md) | merged |
| CTR-S5 | With `GET /api/config` | The `conformance/` project; the stack takes the image as a parameter; `contract/conformance.env`; the response wrapper; first cases: errors and the validation table, config, health, serving and headers; `mise run conformance`; its CI job | CTR-R10 (cases), R24 to R26, R27 (first half), R31 | usable alone | #93 | [report](../reports/CTR/S5_2026-12-15-1544Z_none_conformance-suite.md) | merged |
| CTR-S6 | With the first email | Catalogs and per-email descriptions in `contract/emails/`; the `.po` check reads them | CTR-R23 | usable alone | #94 | [report](../reports/CTR/S6_2026-12-15-1610Z_none_contract-emails.md) | merged |
| CTR-S7 | Before the first authentication migration | The naming convention and its test; `generate:schema`; `contract/schema.sql`; `contract/schema-exclusions/fastapi.txt`; the freshness check | CTR-R16 to R18 | usable alone | #95 | [report](../reports/CTR/S7_2026-12-15-1635Z_none_contract-schema.md) | merged |
| CTR-S8 | In the pull requests of the authentication tables and of sign-up | `contract/stored-formats.md`; `contract/auth-vectors.json` and its test; the sign-up to sign-out cases with the email checks; the Argon2 benchmark in `contract/commands.md` | CTR-R14, R15, R27 (second half) | usable alone | | [report](../reports/CTR/S9_2026-12-22-0845Z_none_conformance-auth-completion.md) | in review |
| CTR-S9 | With accounts completed, as the security suite of ADR-0046 | `conformance/auth/` complete; the `CASE-AUTH-` entries and tests; `auth/` alone against the consumer application; the process-level cases; the fuzzing job | CTR-R28, R30, R32 | usable alone | #133, #134 | [report](../reports/2026-12-16-0520Z_none_security-suite.md), [report](../reports/2026-12-16-0545Z_none_consumer-project.md) | in progress: `conformance/auth/` holds the HTTP cases of the security suite (#133) and `packages/auth/consumer-test/` runs the built package alone (#134); not built: the run of `conformance/auth/` against the consumer application, the OIDC refusals against the mock provider (the cases see only a deployment with no provider), the rate limits across two processes, `conformance/process/`, the fuzzing job |
| CTR-S10 | With the organization routes | The generic tests that read the document (non-member, declared error statuses); organization cases | CTR-R29 | usable alone | #144 | [report](../reports/2026-12-16-1902Z_none_activity-page.md) | in progress: the non-member walk and the organization cases are on `main`; the generic test that every declared error status is a problem document with a listed code is not built |
| CTR-S11 | With the example feature (`items`) and the seed command | Cases for pagination, sorting, merge patch, `ETag` and `If-Match`, `Idempotency-Key` under concurrency, instants with six digits; `seed` in `contract/commands.md` | CTR-R11 (complete for everything built up to the example feature), R21 | usable alone | #153 | [report](../reports/2026-12-17-0004Z_none_seed-command.md) | merged |
| CTR-S12 | With the operations command line | `contract/commands.md` complete, with its test against the command line; the text corrections | CTR-R21, R39 | usable alone | | none | todo |
| CTR-S13 | Once the example feature (`items`) exists: the first slice of the second backend's work | The normalization script; `BACKEND` and suffixed tasks; tolerance of an absent backend folder; the comparison gate; the schema compare job and the proof of CTR-Q12; the gap file reader and `docs/backends.md`; the test selection of ADR-0123; the step in `docs/starting-a-project.md` | CTR-R6, R34 to R38 | usable alone | | [report](../reports/CTR/S13_2026-12-25-0723Z_none_backend-setting.md), [report](../reports/CTR/S13_2026-12-25-0933Z_none_contract-comparison-gate.md), [report](../reports/CTR/S13_2026-12-25-1025Z_none_schema-comparison-job.md), [report](../reports/CTR/S13_2026-12-25-1139Z_none_conformance-gaps-reader.md) | in review: `BACKEND`, the suffixed tasks and the tolerance of an absent backend folder; not built: the rest of the row |

File storage, and data and privacy (account deletion, export, retention purges), have no slice of their own: under the standing rule CTR-R31, their routes arrive with their `CONF-` cases and their proofs with `CASE-` entries, in the base's own pull requests. The same holds for webhooks.

Details no spec states yet are written into the contract files (`contract/behavior-cases.md`, `contract/stored-formats.md`) by the slice that builds each: the cache header of the `/.well-known/` routes (MOB-S10); the start-up refusal when the operator TOTP protection key is missing, the TOTP parameters and the recovery-code length (BKO-S1); the request-identifier and rate-limit header names (CTR-S3 and CTR-S8).

**What must NOT be built before CTR-S13:** no `backend-nest/` or `backend-rust/` folder; no `BACKEND` setting and no suffixed task; no `oasdiff` job, no client comparison, no normalization script; no schema compare job; no gap file and no `docs/backends.md`; no abstraction in the Python code for other languages; no `contract/openapi-operator.json` or `contract/releases/` content (they arrive with the backoffice and mobile specs, once the example feature (`items`) exists).

**What may be done early:** the workspace slice of the mobile spec (MOB-S1: the root pnpm workspace, and `packages/api-client` moved out of the web application) may be done together with CTR-S1, because this spec already assumes `packages/api-client` exists. If it is not, CTR-S1 generates the client where it lives today (`frontend/src/lib/api/`) and MOB-S1 moves it later; `conformance/` (CTR-S5) needs the workspace, so MOB-S1 lands before CTR-S5 at the latest.

### Slicing rationale

- **Each slice rides on the base step that first needs it.** The file is written in the pull request where the format is being chosen (the token format with the first authentication migration, the code registry with the error format). That is when it costs a page; later it is reverse engineering.
- **The first two slices, on the empty shell, carry only what is a breaking change later:** the committed document, the names in it, the settings list. Everything else waits for its first use.
- **The naming convention (CTR-S7) is placed before the first contract table**, because renaming a constraint later is a migration on every derived project.
- **The suite starts with one route** (CTR-S5), so its stack, its wrapper and its CI job are proven while there is almost nothing to test; the security suite (CTR-S9) is then written directly in it and not moved later.
- **CTR-S13 is the only slice that needs a second backend.** It is part of this spec because it changes shared tooling, and it is placed as the first slice of the Nest.js work, done before or together with NEST-S0, which uses it, so the comparison jobs are proven on a real second generator and a real second migration tool. Rust then adds entries, not mechanisms.
- **Main keeps working:** every slice adds files, checks and tests; none changes a response, except CTR-S4, which lands before any route exists.

## Contracts

| Contract | What | Introduced by |
|---|---|---|
| `contract/README.md` | One line per file; the operation identifier rule | CTR-S1 |
| `contract/openapi.json` | Public API document | CTR-S1 |
| `contract/openapi-operator.json`, `contract/releases/` | Reserved; content from the BKO and MOB specs | reserved in CTR-S1 |
| `contract/settings.md` | Environment variables; log keys | CTR-S2 |
| `contract/behavior-cases.md` | `CONF-` and `CASE-` lists; opaque values; validation rules | CTR-S3, grown by every later slice |
| `contract/commands.md` | Required command set; process commands (`serve`, `worker`); executable name | CTR-S3, completed in CTR-S12 |
| `contract/problem-codes.json` | Public error codes | CTR-S4 |
| `contract/conformance.env` | Test settings every backend honors | CTR-S5 |
| `conformance/` | The suite; folders `errors/`, `config/`, `serving/`, `auth/`, `process/`, `organizations/`, `items/` (later `files/`, `webhooks/`, `mobile/`, `operator/`) | CTR-S5 |
| `contract/emails/` | `.po` catalogs; per-email descriptions | CTR-S6 |
| `contract/schema.sql`, `contract/schema-exclusions/fastapi.txt` | Schema snapshot; private objects | CTR-S7 |
| `contract/stored-formats.md`, `contract/auth-vectors.json` | Stored formats; vectors | CTR-S8 |
| `backend-<name>/conformance-gaps.toml`, `docs/backends.md` | Declared gaps; generated parity table | CTR-S13 |
| Tasks | `generate:contract`, `generate:client` (input changed), `generate:schema`, `conformance`; later `BACKEND` and suffixed tasks | CTR-S1, S5, S7, S13 |
| Identifier areas | The closed list of ADR-0124: `AUTH`, `SESSION`, `ORG`, `ITEMS`, `FILES`, `ERR`, `LIST`, `CONC`, `STATIC`, `EMAIL`, `MOBILE`, `OPS`, `PRIV`, `CONFIG`, `PROC`, `JOBS`, `TXN`, `DB`, `HOOKS` | CTR-S3 |

Decision records: ADR-0120 (API contract), ADR-0121 (schema), ADR-0122 (authentication), ADR-0123 (layout, process interface, CI), ADR-0124 (conformance suite), ADR-0125 (compatibility and parity).

## Test plan

Levels: unit (pure logic, scripts) · integration (against real dependencies) · e2e (the conformance suite on the stack) · CI check (a job that must be seen failing once).

| Requirement | Level(s) | Tests |
|---|---|---|
| CTR-R1 | CI check | Boundary rule: nothing under `contract/` or `conformance/` imports a backend |
| CTR-R2 | CI check | Freshness of `contract/openapi.json`: a route changed without regenerating fails |
| CTR-R3 | CI check | The client's freshness check reads the file; a test runs the generator with no backend importable |
| CTR-R4, R5 | unit | Every operation identifier matches the rule; no `-Input`, `-Output` or default validation component in the document; each test seen failing on a planted route |
| CTR-R6 | unit | The normalization script on both nullable spellings, on free text, on `x-operator-*` |
| CTR-R7 | unit | The generate and freshness tasks accept a second document (a fixture) |
| CTR-R8 | unit, CI check | Constants are generated from the file; a code used but unlisted fails; a code listed but unused fails |
| CTR-R9, R10 | e2e | `conformance/errors/`: the table of invalid inputs; malformed JSON, wrong media type, unknown query parameter; set comparison; one fault at a time for shape errors |
| CTR-R11, R12 | CI check | Every `CONF-` in the file has a test title starting with it, and the reverse; identifiers are unique |
| CTR-R13 | CI check | The `CASE-` coverage check fails when a case has no passing test (planted) |
| CTR-R14, R15 | unit | The package's vector test reads `contract/auth-vectors.json`; a changed vector fails |
| CTR-R16 | integration | Every constraint and index of a migrated database follows the convention |
| CTR-R17 | integration, CI check | `generate:schema` twice gives the same bytes; a migration without regenerating fails the freshness check |
| CTR-R18 | unit | The exclusions file names only bookkeeping and job-engine objects |
| CTR-R19 | unit | Two-way comparison of `contract/settings.md` with the settings model; no banned word in a name |
| CTR-R20 | integration | A real log line carries the required keys |
| CTR-R21 | unit | `contract/commands.md` against the command line: names, arguments, exit codes, `--json` shape |
| CTR-R22 | unit | The status mapping covers every engine status; `stalled` is a boolean |
| CTR-R23 | unit, e2e | The `.po` check on `contract/emails/`; texts hold no logic; the suite checks recipient, language, subject and link of each email |
| CTR-R24 | CI check | The suite has no database driver in its dependencies and no import from a backend folder |
| CTR-R25 | e2e | `mise run conformance` passes on the production image; a wrong image parameter fails clearly |
| CTR-R26 | unit, e2e | The wrapper refuses an undeclared status and an invalid body (fixtures); it is used by every case |
| CTR-R27 | e2e | The first `CONF-` cases, listed in the requirement |
| CTR-R28 | e2e | `conformance/auth/`, also run against the consumer application of the package |
| CTR-R29 | e2e | The generic tests; a planted organization route without the member check fails |
| CTR-R30 | e2e | `conformance/process/` in the serial group |
| CTR-R31 | CI check | Reviewed by rule; the `CONF-` two-way check of CTR-R11 catches a case with no entry |
| CTR-R32 | e2e (non-blocking) | The Schemathesis job; reported, never in the aggregate check |
| CTR-R33 | unit | The change-detection plan for a change under `contract/` and under `conformance/` |
| CTR-R34 | unit | The plan with each backend folder removed in turn; tasks read `BACKEND` |
| CTR-R35 | CI check | The comparison gate and the schema compare job, each seen failing on a planted difference |
| CTR-R36 | unit, CI check | The gap reader: declared gap skipped, undeclared difference fails, expired date fails; `docs/backends.md` freshness |
| CTR-R37 | unit | The plan for a pull request, the queue and the nightly run |
| CTR-R38 | unit | The absent-folder test of CTR-R34 follows the document's steps |
| CTR-R39 | none | Reviewed text |

## Closing

<!-- When the last slice is merged: date, lessons learned. -->
